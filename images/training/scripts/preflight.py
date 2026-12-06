#!/usr/bin/env python3
"""Strict, repeatable preflight for Character A's final image/caption pairs."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageOps

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
DEFAULT_ROOT = Path("/workspace/lora-training/character-a/v1")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def image_dhash(image: Image.Image) -> str:
    gray = ImageOps.exif_transpose(image).convert("L").resize((9, 8))
    pixels = list(gray.get_flattened_data())
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (pixels[row * 9 + col] > pixels[row * 9 + col + 1])
    return f"{bits:016x}"


def inspect_image(path: Path, attempts: int = 8) -> tuple[int, int, str, int, str]:
    """Read an image strictly, retrying transient network-volume short reads."""
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            # Read the network-volume file once into RAM. This avoids a known
            # transient short-read pattern from Pillow's many small seeks.
            payload = path.read_bytes()
            with Image.open(io.BytesIO(payload)) as image:
                image.verify()
            with Image.open(io.BytesIO(payload)) as image:
                width, height = image.size
                mode = image.mode
                frames = getattr(image, "n_frames", 1)
                dhash = image_dhash(image)
            return width, height, mode, frames, dhash
        except (OSError, EOFError) as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(0.5)
    assert last_error is not None
    raise last_error


def build_manifest(dataset: Path, min_images: int, trigger: str) -> tuple[dict, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    all_files = [p for p in dataset.iterdir() if p.is_file()] if dataset.is_dir() else []
    images = sorted((p for p in all_files if p.suffix.lower() in IMAGE_EXTENSIONS), key=lambda p: p.name.casefold())
    captions = {p.stem.casefold(): p for p in all_files if p.suffix.lower() == ".txt"}

    if len(images) < min_images:
        errors.append(f"found {len(images)} images; expected at least {min_images}")

    folded_names: dict[str, list[Path]] = defaultdict(list)
    folded_stems: dict[str, list[Path]] = defaultdict(list)
    for image in images:
        folded_names[image.name.casefold()].append(image)
        folded_stems[image.stem.casefold()].append(image)
    for name, paths in folded_names.items():
        if len(paths) > 1:
            errors.append(f"case-insensitive filename collision for {name}: {[p.name for p in paths]}")
    for stem, paths in folded_stems.items():
        if len(paths) > 1:
            errors.append(f"multiple images share stem {stem}: {[p.name for p in paths]}")

    image_stems = {p.stem.casefold() for p in images}
    orphan_captions = sorted(p.name for stem, p in captions.items() if stem not in image_stems)
    if orphan_captions:
        errors.append(f"orphan captions with no image: {orphan_captions}")

    exact_hashes: dict[str, list[str]] = defaultdict(list)
    perceptual_hashes: dict[str, list[str]] = defaultdict(list)
    entries: list[dict] = []

    for image_path in images:
        caption_path = captions.get(image_path.stem.casefold())
        if caption_path is None:
            errors.append(f"missing caption for {image_path.name}")
            continue

        try:
            caption = caption_path.read_text(encoding="utf-8").strip()
        except UnicodeDecodeError:
            errors.append(f"caption is not UTF-8: {caption_path.name}")
            continue
        if not caption:
            errors.append(f"empty caption: {caption_path.name}")
        if trigger.casefold() not in caption.casefold():
            errors.append(f"caption lacks trigger '{trigger}': {caption_path.name}")
        if len(caption) > 1500:
            warnings.append(f"very long caption ({len(caption)} chars): {caption_path.name}")

        try:
            width, height, mode, frames, dhash = inspect_image(image_path)
        except Exception as exc:  # Pillow raises several format-specific errors
            errors.append(f"unreadable image {image_path.name}: {exc}")
            continue

        if width < 512 or height < 512:
            errors.append(f"image is below 512 px on one side: {image_path.name} ({width}x{height})")
        if frames != 1:
            errors.append(f"animated/multi-frame image is not allowed: {image_path.name}")

        image_hash = sha256_file(image_path)
        caption_hash = sha256_file(caption_path)
        exact_hashes[image_hash].append(image_path.name)
        perceptual_hashes[dhash].append(image_path.name)
        entries.append(
            {
                "image": image_path.name,
                "caption": caption_path.name,
                "width": width,
                "height": height,
                "mode": mode,
                "image_sha256": image_hash,
                "caption_sha256": caption_hash,
            }
        )

    for names in exact_hashes.values():
        if len(names) > 1:
            errors.append(f"exact duplicate images: {names}")
    for names in perceptual_hashes.values():
        if len(names) > 1:
            warnings.append(f"visually similar images worth checking: {names}")

    fingerprint_payload = [{k: e[k] for k in ("image", "caption", "image_sha256", "caption_sha256")} for e in entries]
    fingerprint = hashlib.sha256(json.dumps(fingerprint_payload, sort_keys=True).encode()).hexdigest()
    manifest = {
        "schema_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset_directory": str(dataset),
        "trigger": trigger,
        "image_count": len(entries),
        "dataset_fingerprint": fingerprint,
        "items": entries,
    }
    return manifest, errors, warnings


def verify_cache(cache_dir: Path, image_count: int) -> list[str]:
    errors: list[str] = []
    latents = list(cache_dir.glob("*_kr2.safetensors"))
    text = list(cache_dir.glob("*_kr2_te.safetensors"))
    if len(latents) != image_count:
        errors.append(f"latent cache count is {len(latents)}; expected {image_count}")
    if len(text) != image_count:
        errors.append(f"text cache count is {len(text)}; expected {image_count}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, default=DEFAULT_ROOT / "images")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_ROOT / "manifests" / "dataset.json")
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_ROOT / "cache")
    parser.add_argument("--trigger", default="character-a character")
    parser.add_argument("--min-images", type=int, default=20)
    parser.add_argument("--write-manifest", action="store_true")
    parser.add_argument("--verify-manifest", action="store_true")
    parser.add_argument("--require-cache", action="store_true")
    args = parser.parse_args()

    manifest, errors, warnings = build_manifest(args.dataset, args.min_images, args.trigger)
    if args.verify_manifest:
        if not args.manifest.is_file():
            errors.append(f"frozen manifest is missing: {args.manifest}")
        else:
            frozen = json.loads(args.manifest.read_text(encoding="utf-8"))
            if frozen.get("dataset_fingerprint") != manifest["dataset_fingerprint"]:
                errors.append("dataset changed after it was frozen/cached; run cache.sh again intentionally")
    if args.require_cache:
        errors.extend(verify_cache(args.cache_dir, manifest["image_count"]))

    for warning in warnings:
        print(f"WARNING: {warning}", file=sys.stderr)
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)

    if errors:
        print(f"Preflight FAILED: {len(errors)} error(s), {len(warnings)} warning(s).", file=sys.stderr)
        return 1
    if args.write_manifest:
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        args.manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(
        f"Preflight OK: {manifest['image_count']} image/caption pairs, "
        f"fingerprint {manifest['dataset_fingerprint'][:12]}, {len(warnings)} warning(s)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
