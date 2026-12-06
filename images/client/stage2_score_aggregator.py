#!/usr/bin/env python3
"""Aggregate blinded stage-two finalist reviews without choosing a winner."""

from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from client.blind_score_aggregator import load_reviewer_scores


FINALIST_PATTERN = re.compile(r"(?:^|_)(F\d+)(?:_|$)")
PROMPT_IDS = {"P01", "P02", "P03"}
KEY_FIELDS = {"blind_id", "prompt_id", "original_run", "original_image"}


def load_stage2_key(path: Path) -> list[dict[str, str]]:
    try:
        handle = path.open(encoding="utf-8", newline="")
    except OSError as error:
        raise ValueError(f"Could not read blind key {path}: {error}") from error
    with handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if reader.fieldnames is None or set(reader.fieldnames) != KEY_FIELDS:
            raise ValueError(
                "Stage-two blind key must have exactly: "
                + ", ".join(sorted(KEY_FIELDS))
            )
        raw_rows = list(reader)

    rows: list[dict[str, str]] = []
    blind_ids: set[str] = set()
    pairs: set[tuple[str, str]] = set()
    finalists: set[str] = set()
    prompts: set[str] = set()
    for line_number, raw in enumerate(raw_rows, start=2):
        if any(not raw.get(field, "").strip() for field in KEY_FIELDS):
            raise ValueError(f"Stage-two blind key line {line_number} has an empty field.")
        row = {field: raw[field].strip() for field in KEY_FIELDS}
        if row["blind_id"] in blind_ids:
            raise ValueError(f"Stage-two blind key repeats {row['blind_id']}.")
        blind_ids.add(row["blind_id"])
        match = FINALIST_PATTERN.search(row["original_run"])
        if match is None:
            raise ValueError(
                f"Stage-two run does not contain a finalist like F01: {row['original_run']}"
            )
        finalist_id = match.group(1)
        pair = (finalist_id, row["prompt_id"])
        if pair in pairs:
            raise ValueError(f"Stage-two blind key repeats {finalist_id}/{row['prompt_id']}.")
        pairs.add(pair)
        finalists.add(finalist_id)
        prompts.add(row["prompt_id"])
        rows.append({**row, "finalist_id": finalist_id})

    if len(finalists) != 6 or prompts != PROMPT_IDS:
        raise ValueError(
            "Stage-two blind key needs 6 finalists and exactly P01, P02, P03."
        )
    expected = {(finalist, prompt) for finalist in finalists for prompt in PROMPT_IDS}
    if pairs != expected or len(rows) != 18:
        raise ValueError("Stage-two blind key needs all 18 finalist/prompt pairs.")
    return rows


def aggregate_stage2(key_path: Path, reviewer_paths: list[Path]) -> dict[str, Any]:
    if len(reviewer_paths) < 2:
        raise ValueError("At least two reviewer JSON files are required.")
    resolved = [path.resolve() for path in reviewer_paths]
    if len(set(resolved)) != len(resolved):
        raise ValueError("The same reviewer file was provided more than once.")

    key_rows = load_stage2_key(key_path)
    expected_ids = {row["blind_id"] for row in key_rows}
    reviews: dict[str, dict[str, dict[str, float]]] = {}
    for path in reviewer_paths:
        reviewer, scores = load_reviewer_scores(path, expected_ids)
        if reviewer in reviews:
            raise ValueError(f"Reviewer name appears more than once: {reviewer}")
        reviews[reviewer] = scores

    images: list[dict[str, Any]] = []
    prompt_scores: dict[str, dict[str, float]] = {}
    for row in sorted(key_rows, key=lambda item: item["blind_id"]):
        totals = {
            reviewer: scores[row["blind_id"]]["total"]
            for reviewer, scores in reviews.items()
        }
        values = list(totals.values())
        median = float(statistics.median(values))
        prompt_scores.setdefault(row["finalist_id"], {})[row["prompt_id"]] = median
        images.append(
            {
                "blind_id": row["blind_id"],
                "finalist_id": row["finalist_id"],
                "prompt_id": row["prompt_id"],
                "original_run": row["original_run"],
                "reviewer_totals": totals,
                "median_total": median,
                "total_spread": max(values) - min(values),
            }
        )

    rankings = []
    for finalist_id, scores in prompt_scores.items():
        if set(scores) != PROMPT_IDS:
            raise ValueError(f"Missing a prompt score for {finalist_id}.")
        mean = statistics.mean(scores.values())
        lowest = min(scores.values())
        rankings.append(
            {
                "finalist_id": finalist_id,
                "prompt_scores": {key: scores[key] for key in sorted(scores)},
                "mean_prompt_score": mean,
                "lowest_prompt_score": lowest,
                "robust_score": 0.5 * mean + 0.5 * lowest,
            }
        )
    rankings.sort(key=lambda item: (-item["robust_score"], item["finalist_id"]))
    for rank, item in enumerate(rankings, start=1):
        item["rank"] = rank

    return {
        "schema_version": 1,
        "review_complete": True,
        "reviewer_count": len(reviews),
        "reviewers": sorted(reviews),
        "ranking_formula": "0.5 * three_prompt_mean + 0.5 * lowest_prompt",
        "images": images,
        "finalist_rankings": rankings,
    }


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--review", required=True, action="append", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        result = aggregate_stage2(args.key, args.review)
        write_json(args.output, result)
    except ValueError as error:
        print(f"ERROR: {error}")
        return 1
    print(f"Wrote stage-two aggregate: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
