#!/usr/bin/env bash
set -Eeuo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"

ensure_layout
images="$(find "$DATASET_DIR" -maxdepth 1 -type f \( -iname '*.png' -o -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.webp' \) | wc -l)"
captions="$(find "$DATASET_DIR" -maxdepth 1 -type f -iname '*.txt' | wc -l)"
latents="$(find "$MUSUBI_CACHE_DIR" -maxdepth 1 -type f -name '*_kr2.safetensors' | wc -l)"
texts="$(find "$MUSUBI_CACHE_DIR" -maxdepth 1 -type f -name '*_kr2_te.safetensors' | wc -l)"

printf 'Character A v1 training status\n'
printf '  dataset pairs: %s images / %s captions\n' "$images" "$captions"
printf '  caches:        %s latents / %s text embeddings\n' "$latents" "$texts"
printf '  manifest:      %s\n' "$([[ -f "$DATASET_MANIFEST" ]] && echo frozen || echo missing)"
printf '  GPU:           '
nvidia-smi --query-gpu=name,memory.used,memory.free --format=csv,noheader | head -n 1

printf '\nWeights:\n'
find "$OUTPUT_DIR" -maxdepth 1 -type f -name '*.safetensors' -printf '  %f\n' | sort -V || true
printf '\nRecovery states:\n'
find "$OUTPUT_DIR" -mindepth 1 -maxdepth 1 -type d -name '*-state' -printf '  %f\n' | sort -V || true
printf '\nActive training processes:\n'
pgrep -af 'krea2_(train_network|cache_)' || echo '  none'
