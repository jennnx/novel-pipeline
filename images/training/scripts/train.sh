#!/usr/bin/env bash
set -Eeuo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

[[ "${1:-}" == "--yes" ]] || die "training is spendful. Run: $0 --yes"
ensure_layout
verify_install
acquire_lock training
require_free_vram_mb 85000
preflight --verify-manifest --require-cache

if find "$OUTPUT_DIR" -mindepth 1 -maxdepth 1 \( -name '*.safetensors' -o -name '*-state' \) | grep -q .; then
  die "training output already contains weights/state; use resume.sh or archive v1 first"
fi

timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
export TRAINING_ARMED=1
if "$SCRIPT_DIR/run_training.sh" 1600 "$OUTPUT_DIR" character-a-v1 "$LOG_DIR/train-$timestamp.log"; then
  # During an interrupted run, save_last_n_steps_state=1 keeps only the newest
  # step recovery state. A clean finish writes character-a-v1-state, so step states are
  # then redundant and are removed.
  find "$OUTPUT_DIR" -mindepth 1 -maxdepth 1 -type d -name 'character-a-v1-step*-state' -exec rm -rf -- {} +
  echo "Training completed. Weights retained for steps 800, 1000, 1200, 1400, and 1600, plus character-a-v1.safetensors."
fi
