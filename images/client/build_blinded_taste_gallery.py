#!/usr/bin/env python3
"""Build a deterministic, blinded, one-image-at-a-time taste gallery."""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--shuffle-seed", type=int, default=20260721)
    return parser.parse_args()


def replace_once(text: str, pattern: str, replacement: str) -> str:
    updated, count = re.subn(pattern, replacement, text, count=1, flags=re.S)
    if count != 1:
        raise RuntimeError(f"Template replacement failed: {pattern}")
    return updated


def main() -> None:
    args = parse_args()
    spec = json.loads(args.spec.read_text())
    runs = {run["id"]: run for run in spec["runs"]}

    entries = []
    for run_id, run in runs.items():
        run_dir = args.source / run_id
        pngs = sorted(run_dir.glob("*.png"))
        if len(pngs) != 1:
            raise RuntimeError(f"Expected one PNG for {run_id}, found {len(pngs)}")
        status = json.loads((run_dir / "status.json").read_text())
        if status.get("status") not in {"succeeded", "COMPLETED"}:
            raise RuntimeError(f"Run did not succeed: {run_id}")
        entries.append({"run": run, "source": pngs[0]})

    random.Random(args.shuffle_seed).shuffle(entries)
    images_dir = args.destination / "images"
    images_dir.mkdir(parents=True, exist_ok=False)

    manifest = {
        "experiment": spec["name"],
        "shuffle_seed": args.shuffle_seed,
        "purpose": spec["report"]["purpose"],
        "pairs": spec["report"]["pairs"],
        "images": [],
    }
    names = []
    for number, entry in enumerate(entries, start=1):
        run = entry["run"]
        name = f"{number:03d}.png"
        destination = images_dir / name
        try:
            os.link(entry["source"], destination)
        except OSError:
            shutil.copy2(entry["source"], destination)
        names.append(name)
        manifest["images"].append(
            {
                "gallery_name": name,
                "run_id": run["id"],
                "pair": run["id"].split("_")[0],
                "treatment": run["id"].split("_")[1],
                "seed": run["seed"],
                "notes": run["notes"],
                "prompt": run["prompt"],
                "loras": run["loras"],
                "source": str(entry["source"].resolve()),
            }
        )

    args.destination.mkdir(parents=True, exist_ok=True)
    (args.destination / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n"
    )

    html = args.template.read_text()
    html = html.replace("<title>Best of 48</title>", "<title>East Asian Manga Taste 100</title>")
    html = replace_once(
        html,
        r"    const images = \[.*?\n    \];",
        "    const images = " + json.dumps(names, indent=6) + ";",
    )
    html = replace_once(
        html,
        r'    const STORAGE_KEY = ".*?";',
        '    const STORAGE_KEY = "east-asian-manga-taste100-20260721-hearts";',
    )
    html = replace_once(
        html,
        r'    const ABSOLUTE_IMAGE_ROOT = ".*?";',
        f'    const ABSOLUTE_IMAGE_ROOT = "{images_dir.resolve()}/";',
    )
    (args.destination / "index.html").write_text(html)
    print(f"Built {args.destination} with {len(names)} blinded images")


if __name__ == "__main__":
    main()
