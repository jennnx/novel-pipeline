#!/usr/bin/env python3
"""Validate and aggregate blinded image-review scores for stage-one tuning."""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
import sys
from pathlib import Path
from typing import Any


RUBRIC_LIMITS = {
    "photo_realism": 20.0,
    "face_anatomy": 20.0,
    "body_anatomy": 20.0,
    "skin_material": 15.0,
    "prompt_framing": 15.0,
    "artifact_freedom": 10.0,
}
REVIEW_FIELDS = {"blind_id", *RUBRIC_LIMITS, "total"}
MAPPING_REVIEW_LIMITS = {
    "realism": 20.0,
    "face": 20.0,
    "body": 20.0,
    "material": 15.0,
    "adherence": 15.0,
    "artifacts": 10.0,
}
MAPPING_REVIEW_FIELDS = {*MAPPING_REVIEW_LIMITS, "total", "notes"}
KEY_FIELDS = {"blind_id", "prompt_id", "original_run", "original_image"}
CONFIG_PATTERN = re.compile(r"(?:^|_)(C\d+)(?:_|$)")
STAGE_ONE_PROMPTS = {"P01", "P02"}
TOTAL_TOLERANCE = 1e-6
ADJUDICATION_THRESHOLD = 15.0


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ValueError(f"Could not read reviewer file {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Reviewer file is not valid JSON: {path}: {error.msg}"
        ) from error


def load_blind_key(path: Path) -> list[dict[str, str]]:
    """Load and validate the stage-one blind key without exposing it to reviewers."""
    try:
        handle = path.open(encoding="utf-8", newline="")
    except OSError as error:
        raise ValueError(f"Could not read blind key {path}: {error}") from error

    with handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if reader.fieldnames is None or set(reader.fieldnames) != KEY_FIELDS:
            raise ValueError(
                "Blind key must have exactly these tab-separated columns: "
                + ", ".join(sorted(KEY_FIELDS))
            )
        rows = list(reader)

    if not rows:
        raise ValueError("Blind key does not contain any images.")

    seen_blind_ids: set[str] = set()
    seen_config_prompts: set[tuple[str, str]] = set()
    configs: set[str] = set()
    prompts: set[str] = set()
    validated: list[dict[str, str]] = []
    for line_number, row in enumerate(rows, start=2):
        if any(not isinstance(row.get(field), str) or not row[field].strip() for field in KEY_FIELDS):
            raise ValueError(f"Blind key line {line_number} has an empty field.")

        clean = {field: row[field].strip() for field in KEY_FIELDS}
        blind_id = clean["blind_id"]
        prompt_id = clean["prompt_id"]
        if blind_id in seen_blind_ids:
            raise ValueError(f"Blind key repeats blind id: {blind_id}")
        seen_blind_ids.add(blind_id)

        match = CONFIG_PATTERN.search(clean["original_run"])
        if match is None:
            raise ValueError(
                f"Blind key run does not contain a config id like C01: "
                f"{clean['original_run']}"
            )
        config_id = match.group(1)
        pair = (config_id, prompt_id)
        if pair in seen_config_prompts:
            raise ValueError(
                f"Blind key has more than one image for {config_id}/{prompt_id}."
            )
        seen_config_prompts.add(pair)
        configs.add(config_id)
        prompts.add(prompt_id)
        validated.append({**clean, "config_id": config_id})

    if prompts != STAGE_ONE_PROMPTS:
        raise ValueError(
            "Stage-one blind key must contain exactly P01 and P02; found: "
            + ", ".join(sorted(prompts))
        )
    missing_pairs = [
        f"{config_id}/{prompt_id}"
        for config_id in sorted(configs)
        for prompt_id in sorted(STAGE_ONE_PROMPTS)
        if (config_id, prompt_id) not in seen_config_prompts
    ]
    if missing_pairs:
        raise ValueError(
            "Blind key is missing config/prompt image(s): " + ", ".join(missing_pairs)
        )
    if "C01" not in configs:
        raise ValueError("Stage-one blind key must include the C01 control.")
    return validated


def _score_number(value: Any, *, field: str, maximum: float, context: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{context} field '{field}' must be a number.")
    number = float(value)
    if not math.isfinite(number) or not 0 <= number <= maximum:
        raise ValueError(
            f"{context} field '{field}' must be between 0 and {maximum:g}."
        )
    return number


def load_reviewer_scores(
    path: Path, expected_blind_ids: set[str]
) -> tuple[str, dict[str, dict[str, float]]]:
    """Validate one review and require exact, duplicate-free image coverage."""
    value = _read_json(path)
    if not isinstance(value, dict):
        raise ValueError(f"Reviewer file {path} must contain a JSON object.")

    if set(value) == {"reviewer", "scores"}:
        return _load_named_review(path, value, expected_blind_ids)
    return _load_mapping_review(path, value, expected_blind_ids)


def _check_exact_coverage(
    reviewer: str, actual_ids: set[str], expected_blind_ids: set[str]
) -> None:
    missing = sorted(expected_blind_ids - actual_ids)
    unknown = sorted(actual_ids - expected_blind_ids)
    if missing or unknown:
        details: list[str] = []
        if missing:
            details.append("missing: " + ", ".join(missing))
        if unknown:
            details.append("unknown: " + ", ".join(unknown))
        raise ValueError(
            f"Reviewer {reviewer} does not exactly cover the blind key ("
            + "; ".join(details)
            + ")."
        )


def _load_mapping_review(
    path: Path, value: dict[str, Any], expected_blind_ids: set[str]
) -> tuple[str, dict[str, dict[str, float]]]:
    """Load the compact mapping format used by blinded image-review agents."""
    reviewer = path.stem
    _check_exact_coverage(reviewer, set(value), expected_blind_ids)
    scores: dict[str, dict[str, float]] = {}
    for blind_id, raw_score in value.items():
        context = f"Reviewer {reviewer} score {blind_id}"
        if not isinstance(raw_score, dict) or set(raw_score) != MAPPING_REVIEW_FIELDS:
            raise ValueError(
                f"{context} must contain exactly: "
                + ", ".join(sorted(MAPPING_REVIEW_FIELDS))
            )
        if not isinstance(raw_score["notes"], str):
            raise ValueError(f"{context} field 'notes' must be a string.")
        raw_components = {
            field: _score_number(
                raw_score[field], field=field, maximum=maximum, context=context
            )
            for field, maximum in MAPPING_REVIEW_LIMITS.items()
        }
        total = _score_number(
            raw_score["total"], field="total", maximum=100.0, context=context
        )
        component_total = sum(raw_components.values())
        if not math.isclose(
            total, component_total, rel_tol=0.0, abs_tol=TOTAL_TOLERANCE
        ):
            raise ValueError(
                f"{context} total is {total:g}, but its rubric fields add to "
                f"{component_total:g}."
            )
        scores[blind_id] = {
            "photo_realism": raw_components["realism"],
            "face_anatomy": raw_components["face"],
            "body_anatomy": raw_components["body"],
            "skin_material": raw_components["material"],
            "prompt_framing": raw_components["adherence"],
            "artifact_freedom": raw_components["artifacts"],
            "total": total,
        }
    return reviewer, scores


def _load_named_review(
    path: Path, value: dict[str, Any], expected_blind_ids: set[str]
) -> tuple[str, dict[str, dict[str, float]]]:
    """Load the explicit named-review format documented for human reviewers."""
    if set(value) != {"reviewer", "scores"}:
        raise ValueError(
            f"Reviewer file {path} must contain exactly 'reviewer' and 'scores'."
        )
    reviewer = value["reviewer"]
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError(f"Reviewer file {path} needs a non-empty reviewer name.")
    reviewer = reviewer.strip()
    raw_scores = value["scores"]
    if not isinstance(raw_scores, list):
        raise ValueError(f"Reviewer file {path} field 'scores' must be a list.")

    scores: dict[str, dict[str, float]] = {}
    for index, raw_score in enumerate(raw_scores):
        context = f"Reviewer {reviewer} score {index + 1}"
        if not isinstance(raw_score, dict) or set(raw_score) != REVIEW_FIELDS:
            raise ValueError(
                f"{context} must contain exactly: "
                + ", ".join(sorted(REVIEW_FIELDS))
            )
        blind_id = raw_score["blind_id"]
        if not isinstance(blind_id, str) or not blind_id.strip():
            raise ValueError(f"{context} field 'blind_id' must be a non-empty string.")
        blind_id = blind_id.strip()
        if blind_id in scores:
            raise ValueError(f"Reviewer {reviewer} repeats blind id: {blind_id}")

        components = {
            field: _score_number(
                raw_score[field], field=field, maximum=maximum, context=context
            )
            for field, maximum in RUBRIC_LIMITS.items()
        }
        total = _score_number(
            raw_score["total"], field="total", maximum=100.0, context=context
        )
        component_total = sum(components.values())
        if not math.isclose(
            total, component_total, rel_tol=0.0, abs_tol=TOTAL_TOLERANCE
        ):
            raise ValueError(
                f"{context} total is {total:g}, but its rubric fields add to "
                f"{component_total:g}."
            )
        scores[blind_id] = {**components, "total": total}

    _check_exact_coverage(reviewer, set(scores), expected_blind_ids)
    return reviewer, scores


def aggregate_stage_one(
    key_path: Path, reviewer_paths: list[Path]
) -> dict[str, Any]:
    """Validate complete reviews, aggregate blind totals, then reveal mappings."""
    if len(reviewer_paths) < 2:
        raise ValueError("At least two reviewer JSON files are required.")
    resolved_paths = [path.resolve() for path in reviewer_paths]
    if len(set(resolved_paths)) != len(resolved_paths):
        raise ValueError("The same reviewer file was provided more than once.")

    key_rows = load_blind_key(key_path)
    expected_ids = {row["blind_id"] for row in key_rows}
    reviews: dict[str, dict[str, dict[str, float]]] = {}
    for path in reviewer_paths:
        reviewer, scores = load_reviewer_scores(path, expected_ids)
        if reviewer in reviews:
            raise ValueError(f"Reviewer name appears more than once: {reviewer}")
        reviews[reviewer] = scores

    # Only after every review has passed exact coverage and score validation do we
    # attach the hidden config/prompt mapping from key.tsv.
    images: list[dict[str, Any]] = []
    prompt_scores: dict[str, dict[str, float]] = {}
    adjudication: list[str] = []
    for row in sorted(key_rows, key=lambda item: item["blind_id"]):
        blind_id = row["blind_id"]
        totals = {reviewer: scores[blind_id]["total"] for reviewer, scores in reviews.items()}
        values = list(totals.values())
        median_total = float(statistics.median(values))
        spread = max(values) - min(values)
        large_disagreement = spread > ADJUDICATION_THRESHOLD
        # A third independent score is the adjudication. Keep the large spread
        # visible, but use the three-way median instead of requesting judges
        # forever just because the original two values remain far apart.
        needs_adjudication = large_disagreement and len(reviews) < 3
        if needs_adjudication:
            adjudication.append(blind_id)
        config_id = row["config_id"]
        prompt_id = row["prompt_id"]
        prompt_scores.setdefault(config_id, {})[prompt_id] = median_total
        images.append(
            {
                "blind_id": blind_id,
                "config_id": config_id,
                "prompt_id": prompt_id,
                "original_run": row["original_run"],
                "original_image": row["original_image"],
                "reviewer_totals": totals,
                "median_total": median_total,
                "total_spread": spread,
                "large_disagreement": large_disagreement,
                "needs_adjudication": needs_adjudication,
            }
        )

    rankings: list[dict[str, Any]] = []
    for config_id, scores in prompt_scores.items():
        p01 = scores["P01"]
        p02 = scores["P02"]
        mean_score = (p01 + p02) / 2.0
        lower_score = min(p01, p02)
        ranking_score = 0.5 * mean_score + 0.5 * lower_score
        rankings.append(
            {
                "config_id": config_id,
                "is_control": config_id == "C01",
                "prompt_scores": {"P01": p01, "P02": p02},
                "mean_prompt_score": mean_score,
                "lower_prompt_score": lower_score,
                "ranking_score": ranking_score,
            }
        )
    rankings.sort(key=lambda item: (-item["ranking_score"], item["config_id"]))
    for rank, item in enumerate(rankings, start=1):
        item["rank"] = rank

    control = next(item for item in rankings if item["is_control"])
    return {
        "schema_version": 1,
        "review_complete": True,
        "reviewer_count": len(reviews),
        "reviewers": sorted(reviews),
        "rubric_limits": RUBRIC_LIMITS,
        "adjudication_threshold": ADJUDICATION_THRESHOLD,
        "adjudication_required": adjudication,
        "finalist_selection_ready": not adjudication,
        "selection_note": (
            "Rankings are evidence only. Keep C01 as a control in the finalist set."
            if not adjudication
            else "Resolve flagged reviewer disagreements before choosing finalists."
        ),
        "control": control,
        "images": images,
        "config_rankings": rankings,
    }


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(
        json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate and aggregate complete stage-one blind reviews."
    )
    parser.add_argument("--key", required=True, type=Path, help="Blind key.tsv path")
    parser.add_argument(
        "--review",
        action="append",
        required=True,
        type=Path,
        help="Reviewer JSON path; provide at least twice",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Write aggregate JSON here; defaults to stdout",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = aggregate_stage_one(args.key, args.review)
        if args.output is None:
            json.dump(result, sys.stdout, indent=2, ensure_ascii=False)
            sys.stdout.write("\n")
        else:
            write_json(args.output, result)
            print(f"Wrote blind-score aggregate: {args.output}")
        return 0
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
