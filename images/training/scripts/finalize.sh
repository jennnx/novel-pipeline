#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

[[ "${1:-}" == "--yes" ]] || die "finalization writes the archive and model-library links. Run: $0 --yes"

readonly RUN_NAME="character-a-v1"
readonly EXPECTED_PAIRS=121
readonly MODEL_LIBRARY_DIR="/workspace/models/loras/$RUN_NAME"
readonly EXPORT_MANIFEST="$CHARACTER_ROOT/manifests/export-manifest.json"
readonly RUN_MANIFEST="$CHARACTER_ROOT/manifests/training-run.json"
readonly OUTPUT_HASHES="$CHARACTER_ROOT/manifests/output-sha256.txt"
readonly VALIDATION_LOG="$LOG_DIR/validation.log"
readonly RETAINED_STEPS=(800 1000 1200 1400 1600)

ensure_layout
verify_install
# train.sh and resume.sh hold this same lock for their full lifetime. Taking it
# here makes finalization refuse an active run instead of racing its last save.
acquire_lock training

timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
validation_tmp="$(mktemp "$LOG_DIR/.validation-$timestamp.XXXXXX")"
run_manifest_tmp="$(mktemp "$CHARACTER_ROOT/manifests/.training-run.XXXXXX")"
hashes_tmp="$(mktemp "$CHARACTER_ROOT/manifests/.output-sha256.XXXXXX")"
model_run_tmp=""
model_hash_tmp=""

cleanup() {
  local status=$?
  rm -f -- "$run_manifest_tmp" "$hashes_tmp"
  [[ -z "$model_run_tmp" ]] || rm -f -- "$model_run_tmp"
  [[ -z "$model_hash_tmp" ]] || rm -f -- "$model_hash_tmp"
  if (( status != 0 )) && [[ -f "$validation_tmp" ]]; then
    local failed_log="$LOG_DIR/validation-failed-$timestamp.log"
    mv -f -- "$validation_tmp" "$failed_log"
    printf 'Finalization refused. Evidence: %s\n' "$failed_log" >&2
  else
    rm -f -- "$validation_tmp"
  fi
  exit "$status"
}
trap cleanup EXIT

log() {
  printf '%s\n' "$*" | tee -a "$validation_tmp"
}

refuse() {
  log "ERROR: $*"
  return 1
}

log "Character A v1 final validation"
log "started_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"

# This is read-only. It checks the frozen dataset fingerprint and both cache
# populations without rewriting the dataset or either manifest.
if ! preflight \
  --dataset "$DATASET_DIR" \
  --manifest "$DATASET_MANIFEST" \
  --cache-dir "$MUSUBI_CACHE_DIR" \
  --trigger "character-a character" \
  --min-images "$EXPECTED_PAIRS" \
  --verify-manifest \
  --require-cache 2>&1 | tee -a "$validation_tmp"; then
  refuse "dataset, frozen manifest, or cache preflight failed"
fi

[[ -s "$DATASET_MANIFEST" ]] || refuse "frozen dataset manifest is missing: $DATASET_MANIFEST"
[[ -s "$EXPORT_MANIFEST" ]] || refuse "export manifest is missing: $EXPORT_MANIFEST"

expected_weights=()
for step in "${RETAINED_STEPS[@]}"; do
  printf -v padded '%08d' "$step"
  expected_weights+=("$RUN_NAME-step${padded}.safetensors")
done
expected_weights+=("$RUN_NAME.safetensors")

for name in "${expected_weights[@]}"; do
  [[ -s "$OUTPUT_DIR/$name" ]] || refuse "required completed-run weight is missing: $OUTPUT_DIR/$name"
done

mapfile -t actual_numbered < <(
  find "$OUTPUT_DIR" -maxdepth 1 -type f -name "$RUN_NAME-step*.safetensors" -printf '%f\n' | sort -V
)
expected_numbered=("${expected_weights[@]:0:${#RETAINED_STEPS[@]}}")
if [[ "${actual_numbered[*]}" != "${expected_numbered[*]}" ]]; then
  refuse "numbered checkpoints do not exactly match retained steps 800, 1000, 1200, 1400, and 1600"
fi

[[ -d "$OUTPUT_DIR/$RUN_NAME-state" ]] || \
  refuse "final recovery state is missing; training did not finish cleanly"
if find "$OUTPUT_DIR" -mindepth 1 -maxdepth 1 -type d -name "$RUN_NAME-step*-state" -print -quit | grep -q .; then
  refuse "step recovery state still exists; training cleanup has not completed"
fi

mapfile -t training_logs < <(
  find "$LOG_DIR" -maxdepth 1 -type f \( -name 'train-*.log' -o -name 'resume-*.log' \) -printf '%T@ %p\n' \
    | sort -n | cut -d' ' -f2-
)
(( ${#training_logs[@]} > 0 )) || refuse "no full training or resume log exists"
training_log="${training_logs[-1]}"
[[ -s "$training_log" ]] || refuse "latest training log is empty: $training_log"
find "$LOG_DIR" -maxdepth 1 -type f -name 'cache-*.log' -size +0c -print -quit | grep -q . || \
  refuse "no completed cache log exists"
find "$LOG_DIR" -maxdepth 1 -type f -name 'dryrun-*.log' -size +0c -print -quit | grep -q . || \
  refuse "no completed dry-run log exists"

musubi_commit="$(git -C "$MUSUBI_ROOT" rev-parse HEAD)"
gpu_name="$(nvidia-smi --query-gpu=name --format=csv,noheader | head -n 1 | sed 's/[[:space:]]*$//')"
gpu_memory_mib="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | head -n 1 | tr -d ' ')"

if ! "$PY" - \
  "$OUTPUT_DIR" \
  "$DATASET_DIR" \
  "$DATASET_MANIFEST" \
  "$EXPORT_MANIFEST" \
  "$training_log" \
  "$run_manifest_tmp" \
  "$hashes_tmp" \
  "$validation_tmp" \
  "$musubi_commit" \
  "$gpu_name" \
  "$gpu_memory_mib" <<'PY'
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from safetensors import safe_open

(
    output_dir_arg,
    dataset_dir_arg,
    dataset_manifest_arg,
    export_manifest_arg,
    training_log_arg,
    run_manifest_out_arg,
    hashes_out_arg,
    validation_log_arg,
    musubi_commit,
    gpu_name,
    gpu_memory_mib_arg,
) = sys.argv[1:]

output_dir = Path(output_dir_arg)
dataset_dir = Path(dataset_dir_arg)
dataset_manifest_path = Path(dataset_manifest_arg)
export_manifest_path = Path(export_manifest_arg)
training_log_path = Path(training_log_arg)
run_manifest_out = Path(run_manifest_out_arg)
hashes_out = Path(hashes_out_arg)
validation_log = Path(validation_log_arg)

run_name = "character-a-v1"
expected_pairs = 121
retained_steps = [800, 1000, 1200, 1400, 1600]
weight_names = [f"{run_name}-step{step:08d}.safetensors" for step in retained_steps]
weight_names.append(f"{run_name}.safetensors")


def fail(message: str) -> None:
    raise RuntimeError(message)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        fail(f"cannot read JSON manifest {path}: {exc}")
    if not isinstance(value, dict):
        fail(f"manifest root is not an object: {path}")
    return value


def safe_dataset_file(relative_name: str, expected_suffix: str) -> Path:
    relative = Path(relative_name)
    if relative.is_absolute() or len(relative.parts) != 1 or relative.suffix.lower() != expected_suffix:
        fail(f"unsafe or unexpected dataset filename in manifest: {relative_name}")
    return dataset_dir / relative


dataset_manifest = load_json(dataset_manifest_path)
export_manifest = load_json(export_manifest_path)

dataset_items = dataset_manifest.get("items")
if dataset_manifest.get("image_count") != expected_pairs or not isinstance(dataset_items, list):
    fail("frozen dataset manifest does not describe exactly 121 items")
if len(dataset_items) != expected_pairs:
    fail(f"frozen dataset manifest item count is {len(dataset_items)}; expected 121")

dataset_names: set[tuple[str, str]] = set()
for item in dataset_items:
    if not isinstance(item, dict):
        fail("frozen dataset manifest contains a non-object item")
    image_name = item.get("image")
    caption_name = item.get("caption")
    if not isinstance(image_name, str) or not isinstance(caption_name, str):
        fail("frozen dataset manifest item lacks image/caption names")
    image_path = safe_dataset_file(image_name, Path(image_name).suffix.lower())
    if image_path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
        fail(f"unsupported image suffix in dataset manifest: {image_name}")
    caption_path = safe_dataset_file(caption_name, ".txt")
    if not image_path.is_file() or not caption_path.is_file():
        fail(f"dataset pair is missing: {image_name} / {caption_name}")
    if sha256_file(image_path) != item.get("image_sha256"):
        fail(f"image hash differs from frozen dataset manifest: {image_name}")
    if sha256_file(caption_path) != item.get("caption_sha256"):
        fail(f"caption hash differs from frozen dataset manifest: {caption_name}")
    dataset_names.add((image_name, caption_name))

export_entries = export_manifest.get("entries")
if (
    export_manifest.get("image_count") != expected_pairs
    or export_manifest.get("caption_count") != expected_pairs
    or not isinstance(export_entries, list)
    or len(export_entries) != expected_pairs
):
    fail("export manifest does not describe exactly 121 image/caption pairs")

export_names: set[tuple[str, str]] = set()
for entry in export_entries:
    if not isinstance(entry, dict):
        fail("export manifest contains a non-object entry")
    image_rel = Path(str(entry.get("target_image", "")))
    caption_rel = Path(str(entry.get("target_caption", "")))
    if image_rel.parent != Path("images") or caption_rel.parent != Path("images"):
        fail("export manifest target escapes the images directory")
    image_path = safe_dataset_file(image_rel.name, image_rel.suffix.lower())
    caption_path = safe_dataset_file(caption_rel.name, ".txt")
    if sha256_file(image_path) != entry.get("image_sha256"):
        fail(f"image hash differs from export manifest: {image_rel.name}")
    if sha256_file(caption_path) != entry.get("caption_sha256"):
        fail(f"caption hash differs from export manifest: {caption_rel.name}")
    export_names.add((image_rel.name, caption_rel.name))

if dataset_names != export_names:
    fail("frozen dataset manifest and export manifest describe different pairs")

raw_log = training_log_path.read_text(encoding="utf-8", errors="replace")
normalized_log = raw_log.replace("\r", "\n")
for marker in ("Traceback", "CUDA out of memory", "OutOfMemoryError", "RuntimeError"):
    if marker.casefold() in normalized_log.casefold():
        fail(f"training log contains fatal marker: {marker}")
if re.search(r"avr_loss=(?:nan|[-+]?inf)(?:\W|$)", normalized_log, re.IGNORECASE):
    fail("training log contains a non-finite average loss")
if not re.search(r"steps:\s*100%[^\n]*1600/1600", normalized_log):
    fail("training log has no completed 1600/1600 progress record")
loss_matches = re.findall(r"avr_loss=([^\],\s]+)", normalized_log)
if not loss_matches:
    fail("training log has no average-loss record")
try:
    final_average_loss = float(loss_matches[-1])
except ValueError as exc:
    fail(f"final average loss is not numeric: {loss_matches[-1]} ({exc})")
if not math.isfinite(final_average_loss):
    fail("final average loss is not finite")

artifacts: list[dict] = []
tensor_counts: set[int] = set()
metadata_counts: set[int] = set()
hash_lines: list[str] = []
for name in weight_names:
    path = output_dir / name
    try:
        with safe_open(path, framework="pt", device="cpu") as handle:
            tensor_count = len(handle.keys())
            metadata_count = len(handle.metadata() or {})
    except Exception as exc:
        fail(f"safetensors readability failed for {name}: {exc}")
    if tensor_count <= 0:
        fail(f"safetensors file contains no tensors: {name}")
    digest = sha256_file(path)
    artifact = {
        "name": name,
        "bytes": path.stat().st_size,
        "sha256": digest,
        "tensor_count": tensor_count,
        "metadata_keys": metadata_count,
    }
    artifacts.append(artifact)
    tensor_counts.add(tensor_count)
    metadata_counts.add(metadata_count)
    hash_lines.append(f"{digest}  {name}")

if len(tensor_counts) != 1:
    fail(f"checkpoint tensor counts differ: {sorted(tensor_counts)}")
if len(metadata_counts) != 1:
    fail(f"checkpoint metadata counts differ: {sorted(metadata_counts)}")

completed_at = datetime.fromtimestamp(
    (output_dir / f"{run_name}.safetensors").stat().st_mtime,
    tz=timezone.utc,
).isoformat()
run_manifest = {
    "run_id": run_name,
    "status": "completed",
    "gpu": gpu_name,
    "gpu_memory_mib": int(gpu_memory_mib_arg),
    "training_completed_utc": completed_at,
    "final_average_loss": final_average_loss,
    "dataset_pairs": expected_pairs,
    "dataset_trigger": "character-a character",
    "dataset_fingerprint": dataset_manifest.get("dataset_fingerprint"),
    "dataset_manifest_sha256": sha256_file(dataset_manifest_path),
    "dataset_sha256": export_manifest.get("dataset_sha256"),
    "export_manifest_sha256": sha256_file(export_manifest_path),
    "training_log": training_log_path.name,
    "training_log_sha256": sha256_file(training_log_path),
    "musubi_tuner_commit": musubi_commit,
    "recipe": {
        "max_train_steps": 1600,
        "save_every_n_steps": 200,
        "retained_steps": retained_steps,
        "optimizer": "AdamW",
        "learning_rate": 0.0001,
        "lr_scheduler": "constant",
        "network_dim": 32,
        "network_alpha": 32,
        "precision": "bfloat16",
        "timestep_sampling": "krea2_shift",
        "weighting_scheme": "none",
        "gradient_checkpointing": False,
        "block_swap": 0,
        "fp8": False,
        "seed": 42,
    },
    "artifacts": artifacts,
}

run_manifest_out.write_text(json.dumps(run_manifest, indent=2) + "\n", encoding="utf-8")
hashes_out.write_text("\n".join(hash_lines) + "\n", encoding="utf-8")
with validation_log.open("a", encoding="utf-8") as log:
    log.write("Manifest and log validation OK\n")
    log.write(f"dataset_pairs={expected_pairs}\n")
    log.write(f"dataset_fingerprint={dataset_manifest.get('dataset_fingerprint')}\n")
    log.write(f"final_average_loss={final_average_loss}\n")
    for artifact in artifacts:
        log.write(
            f"{artifact['name']}: {artifact['bytes']} bytes, "
            f"{artifact['tensor_count']} tensors, metadata={artifact['metadata_keys']}, "
            f"sha256={artifact['sha256']}\n"
        )
PY
then
  refuse "checkpoint, manifest, hash, or training-log validation failed"
fi

mkdir -p -- "$MODEL_LIBRARY_DIR"

# Check every destination before creating any link. Existing files are accepted
# only when they are already the exact hard link this script would create.
for name in "${expected_numbered[@]}"; do
  source_path="$OUTPUT_DIR/$name"
  destination="$MODEL_LIBRARY_DIR/$name"
  if [[ -e "$destination" && ! "$source_path" -ef "$destination" ]]; then
    refuse "model-library destination exists but is not the archive hard link: $destination"
  fi
  [[ "$(stat -c '%d' "$source_path")" == "$(stat -c '%d' "$MODEL_LIBRARY_DIR")" ]] || \
    refuse "training archive and model library are on different filesystems; cannot hard-link safely"
done

if [[ -e "$MODEL_LIBRARY_DIR/$RUN_NAME.safetensors" ]]; then
  refuse "generic trainer-final alias must not exist in the production model library"
fi

for name in "${expected_numbered[@]}"; do
  source_path="$OUTPUT_DIR/$name"
  destination="$MODEL_LIBRARY_DIR/$name"
  if [[ ! -e "$destination" ]]; then
    ln -- "$source_path" "$destination"
    log "hard-linked $name"
  else
    log "hard-link already correct: $name"
  fi
  [[ "$source_path" -ef "$destination" ]] || refuse "hard-link verification failed: $name"
done

# Publish the validation records atomically only after every check and link has
# succeeded. The model library receives ordinary manifest copies, never another
# name for the generic final weight.
chmod 0644 -- "$run_manifest_tmp" "$hashes_tmp"
mv -f -- "$run_manifest_tmp" "$RUN_MANIFEST"
mv -f -- "$hashes_tmp" "$OUTPUT_HASHES"

model_run_tmp="$(mktemp "$MODEL_LIBRARY_DIR/.training-run.XXXXXX")"
model_hash_tmp="$(mktemp "$MODEL_LIBRARY_DIR/.output-sha256.XXXXXX")"
cp -- "$RUN_MANIFEST" "$model_run_tmp"
cp -- "$OUTPUT_HASHES" "$model_hash_tmp"
chmod 0644 -- "$model_run_tmp" "$model_hash_tmp"
mv -f -- "$model_run_tmp" "$MODEL_LIBRARY_DIR/training-run.json"
mv -f -- "$model_hash_tmp" "$MODEL_LIBRARY_DIR/output-sha256.txt"

log "numbered_checkpoint_links=${#expected_numbered[@]}"
log "generic_final_archived_only=$OUTPUT_DIR/$RUN_NAME.safetensors"
log "training_run_manifest=$RUN_MANIFEST"
log "output_hashes=$OUTPUT_HASHES"
log "completed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
log "Validation OK"

chmod 0644 -- "$validation_tmp"
mv -f -- "$validation_tmp" "$VALIDATION_LOG"
trap - EXIT
printf 'Character A v1 archive finalized. Validation: %s\n' "$VALIDATION_LOG"
