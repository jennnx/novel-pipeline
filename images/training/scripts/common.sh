#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=env.sh
source "$SCRIPT_DIR/env.sh"

die() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

ensure_layout() {
  mkdir -p "$DATASET_DIR" "$MUSUBI_CACHE_DIR" "$OUTPUT_DIR" \
    "$DRYRUN_OUTPUT_DIR" "$LOG_DIR" "$LOCK_DIR" \
    "$CHARACTER_ROOT/manifests" "$CHARACTER_ROOT/incoming" \
    "$HF_HOME" "$TORCH_HOME" "$PIP_CACHE_DIR"
}

verify_install() {
  [[ -x "$PY" ]] || die "training Python is missing: $PY"
  [[ -x "$ACCELERATE" ]] || die "accelerate is missing: $ACCELERATE"
  [[ -f "$MUSUBI_ROOT/krea2_train_network.py" ]] || die "Musubi Krea trainer is missing"
  local commit
  commit="$(git -C "$MUSUBI_ROOT" rev-parse HEAD)"
  [[ "$commit" == "30c658c4f4b0bf05038b3346eff9670259b10fc7" ]] || \
    die "unexpected Musubi commit: $commit"
  [[ -s "$KREA_RAW" ]] || die "Krea 2 Raw BF16 model is missing: $KREA_RAW"
  [[ -s "$QWEN3_VL" ]] || die "Qwen3-VL 4B encoder is missing: $QWEN3_VL"
  [[ -s "$QWEN_VAE" ]] || die "Qwen Image VAE is missing: $QWEN_VAE"
}

acquire_lock() {
  local name="$1"
  ensure_layout
  exec 9>"$LOCK_DIR/$name.lock"
  flock -n 9 || die "another $name process is already running"
}

require_free_vram_mb() {
  local required="$1"
  local free
  free="$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits | head -n 1 | tr -d ' ')"
  [[ "$free" =~ ^[0-9]+$ ]] || die "could not read free GPU memory"
  (( free >= required )) || die "only ${free} MiB VRAM is free; ${required} MiB is required. Stop ComfyUI or other GPU work first."
}

preflight() {
  "$PY" "$SCRIPT_DIR/preflight.py" "$@"
}
