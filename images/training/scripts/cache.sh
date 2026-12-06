#!/usr/bin/env bash
set -Eeuo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

ensure_layout
verify_install
acquire_lock cache
require_free_vram_mb 30000

if [[ "${1:-}" == "--reset" ]]; then
  find "$MUSUBI_CACHE_DIR" -mindepth 1 -maxdepth 1 -type f -name '*_kr2*.safetensors' -delete
fi

preflight --write-manifest

timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
log="$LOG_DIR/cache-$timestamp.log"
{
  echo "Caching Character A latents..."
  "$PY" "$MUSUBI_ROOT/krea2_cache_latents.py" \
    --dataset_config "$DATASET_CONFIG" \
    --vae "$QWEN_VAE" \
    --skip_existing

  echo "Caching Character A text-encoder outputs..."
  "$PY" "$MUSUBI_ROOT/krea2_cache_text_encoder_outputs.py" \
    --dataset_config "$DATASET_CONFIG" \
    --text_encoder "$QWEN3_VL" \
    --text_encoder_dtype bf16 \
    --batch_size 1 \
    --num_workers 1 \
    --skip_existing

  preflight --verify-manifest --require-cache
} 2>&1 | tee "$log"

echo "Cache ready. Log: $log"
