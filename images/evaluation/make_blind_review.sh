#!/usr/bin/env bash

set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 ]]; then
  echo "Usage: $0 EXPERIMENT_DIR [REVIEW_DIR]" >&2
  exit 2
fi

experiment_dir=$(cd "$1" && pwd)
review_dir=${2:-"$experiment_dir/_blind_review"}

if [[ -e "$review_dir" ]]; then
  echo "Review directory already exists: $review_dir" >&2
  exit 2
fi
if ! command -v magick >/dev/null 2>&1; then
  echo "ImageMagick is required (missing: magick)." >&2
  exit 2
fi

mkdir -p "$review_dir/blind"
printf 'blind_id\tprompt_id\toriginal_run\toriginal_image\n' > "$review_dir/key.tsv"

for prompt_id in P01 P02 P03; do
  candidates=$(mktemp)
  found=0
  while IFS= read -r image; do
    found=1
    digest=$(printf '%s|%s' 'blind-review-20260715' "$image" | shasum -a 256 | awk '{print $1}')
    printf '%s\t%s\n' "$digest" "$image" >> "$candidates"
  done < <(find "$experiment_dir" -mindepth 2 -maxdepth 2 -type f \
    \( -iname '*.png' -o -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.webp' \) \
    -path "*_${prompt_id}_*" | sort)

  if [[ $found -eq 0 ]]; then
    rm -f "$candidates"
    continue
  fi

  sorted=$(mktemp)
  sort "$candidates" > "$sorted"
  rm -f "$candidates"

  index=0
  while IFS=$'\t' read -r _ image; do
    index=$((index + 1))
    blind_id=$(printf '%s_B%03d' "$prompt_id" "$index")
    suffix=${image##*.}
    destination="$review_dir/blind/${blind_id}.${suffix}"
    ln -s "$image" "$destination"
    original_run=$(basename "$(dirname "$image")")
    printf '%s\t%s\t%s\t%s\n' \
      "$blind_id" "$prompt_id" "$original_run" "$image" >> "$review_dir/key.tsv"
  done < "$sorted"
  rm -f "$sorted"

  images=()
  while IFS= read -r image; do
    images[${#images[@]}]="$image"
  done < <(find "$review_dir/blind" -maxdepth 1 -type l -name "${prompt_id}_B*" | sort)
  chunk=0
  for ((start=0; start<${#images[@]}; start+=15)); do
    chunk=$((chunk + 1))
    part=("${images[@]:start:15}")
    magick montage "${part[@]}" \
      -thumbnail '360x540>' \
      -set label '%t' \
      -pointsize 18 \
      -tile 5x3 \
      -geometry '+12+28' \
      "$review_dir/${prompt_id}_sheet_${chunk}.jpg"
  done
done

echo "Blind review: $review_dir"
echo "Keep key.tsv away from blinded reviewers until scoring is finished."
