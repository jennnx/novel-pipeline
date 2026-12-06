#!/usr/bin/env bash
set -Eeuo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

ensure_layout
verify_install
acquire_lock training
require_free_vram_mb 85000
preflight --verify-manifest --require-cache

if find "$DRYRUN_OUTPUT_DIR" -mindepth 1 -maxdepth 1 -type f -o -type d | grep -q .; then
  die "dry-run output is not empty; move or remove it intentionally before rerunning"
fi

timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
export TRAINING_ARMED=1
"$SCRIPT_DIR/run_training.sh" 50 "$DRYRUN_OUTPUT_DIR" character-a-v1-dryrun "$LOG_DIR/dryrun-$timestamp.log"
echo "50-step dry run completed: $DRYRUN_OUTPUT_DIR/character-a-v1-dryrun.safetensors"
