#!/usr/bin/env bash
set -Eeuo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

[[ "${1:-}" == "--yes" ]] || die "resume is spendful. Run: $0 --yes [STATE_DIR]"
ensure_layout
verify_install
acquire_lock training
require_free_vram_mb 85000
preflight --verify-manifest --require-cache

if [[ -f "$OUTPUT_DIR/character-a-v1.safetensors" ]]; then
  die "character-a-v1.safetensors already exists; the run appears complete"
fi

state="${2:-}"
if [[ -z "$state" ]]; then
  state="$(find "$OUTPUT_DIR" -mindepth 1 -maxdepth 1 -type d -name 'character-a-v1-step*-state' -print | sort -V | tail -n 1)"
fi
[[ -n "$state" && -d "$state" ]] || die "no recovery state found"

timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
export TRAINING_ARMED=1
if "$SCRIPT_DIR/run_training.sh" 1600 "$OUTPUT_DIR" character-a-v1 "$LOG_DIR/resume-$timestamp.log" "$state"; then
  find "$OUTPUT_DIR" -mindepth 1 -maxdepth 1 -type d -name 'character-a-v1-step*-state' -exec rm -rf -- {} +
  echo "Training resumed and completed. Final recovery state: $OUTPUT_DIR/character-a-v1-state"
fi
