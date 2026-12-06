"""Deterministic, file-based preparation for a character LoRA dataset.

This module deliberately does not train a LoRA or call RunPod. It creates
small candidate folders that humans or parallel workers can generate and
review without sharing mutable state.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import random
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from client.generation_config import resolve_generation_config
from client.workflow_builder import MAX_SEED, build_job_payload


SCHEMA_VERSION = 1
REVIEW_STATES = ("candidates", "approved", "rejected", "holdout")
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
TEMPLATE_PATH = Path(__file__).with_name("templates") / "character_brief.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ValueError(f"Missing file: {path}") from error
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON in {path}: {error.msg}") from error


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    os.replace(temporary, path)


def _safe_name(value: str, label: str) -> str:
    if not isinstance(value, str) or not SAFE_NAME.fullmatch(value):
        raise ValueError(
            f"{label} must use only letters, numbers, dots, dashes, and underscores."
        )
    return value


def _required_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string.")
    text = value.strip()
    if "TODO" in text.upper() or "REPLACE" in text.upper():
        raise ValueError(f"{label} still contains a template placeholder.")
    return text


def _text_list(value: Any, label: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValueError(f"{label} must be a non-empty list.")
    return [_required_text(item, f"{label}[{index}]") for index, item in enumerate(value)]


def _load_brief(workspace: Path) -> dict[str, Any]:
    brief_path = workspace / "brief.json"
    brief = _read_json(brief_path)
    if not isinstance(brief, dict):
        raise ValueError(f"{brief_path} must contain a JSON object.")
    if brief.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"{brief_path} must use schema_version {SCHEMA_VERSION}.")

    _required_text(brief.get("character_name"), "character_name")
    trigger = _safe_name(_required_text(brief.get("trigger"), "trigger"), "trigger")
    if trigger == "character_unique_trigger":
        raise ValueError("trigger still contains the template placeholder.")
    age = brief.get("adult_age")
    if isinstance(age, bool) or not isinstance(age, int) or age < 18:
        raise ValueError("adult_age must be an integer of 18 or older.")

    allow_repeated_variants = brief.get("allow_repeated_variants", False)
    if not isinstance(allow_repeated_variants, bool):
        raise ValueError("allow_repeated_variants must be true or false.")

    appearance = brief.get("appearance")
    if not isinstance(appearance, dict):
        raise ValueError("appearance must be an object.")
    for field in ("face", "hair", "skin", "body", "distinctive_marks"):
        _required_text(appearance.get(field), f"appearance.{field}")

    axes = brief.get("axes")
    if not isinstance(axes, dict):
        raise ValueError("axes must be an object.")
    for field in ("framings", "poses", "expressions", "cameras", "lighting", "settings"):
        _text_list(axes.get(field), f"axes.{field}")

    wardrobes = axes.get("wardrobes")
    if not isinstance(wardrobes, list) or not wardrobes:
        raise ValueError("axes.wardrobes must be a non-empty list.")
    keys: set[str] = set()
    for index, item in enumerate(wardrobes):
        if not isinstance(item, dict):
            raise ValueError(f"axes.wardrobes[{index}] must be an object.")
        key = _safe_name(
            _required_text(item.get("key"), f"axes.wardrobes[{index}].key"),
            f"axes.wardrobes[{index}].key",
        )
        if key in keys:
            raise ValueError(f"Duplicate wardrobe key: {key}")
        keys.add(key)
        _required_text(item.get("text"), f"axes.wardrobes[{index}].text")
        weight = item.get("weight")
        if isinstance(weight, bool) or not isinstance(weight, int) or not 1 <= weight <= 100:
            raise ValueError(f"axes.wardrobes[{index}].weight must be an integer from 1 to 100.")
    return brief


def initialize_workspace(workspace: Path, *, template_path: Path = TEMPLATE_PATH) -> Path:
    """Create an empty workspace without overwriting an existing brief."""
    workspace = workspace.resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    for state in REVIEW_STATES:
        (workspace / state).mkdir(exist_ok=True)

    brief_path = workspace / "brief.json"
    if not brief_path.exists():
        try:
            brief_path.write_text(template_path.read_text(encoding="utf-8"), encoding="utf-8")
        except OSError as error:
            raise ValueError(f"Could not initialize brief: {error}") from error
    return brief_path


def _weighted_wardrobes(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return list(itertools.chain.from_iterable([[item] * item["weight"] for item in items]))


def _shuffled(values: Iterable[Any], rng: random.Random) -> list[Any]:
    result = list(values)
    rng.shuffle(result)
    return result


def _variant_stream(brief: dict[str, Any], seed: int) -> Iterable[dict[str, str]]:
    """Yield a stable, varied stream without repeating a full configuration."""
    rng = random.Random(seed)
    axes = brief["axes"]
    values = {
        "framing": _shuffled(axes["framings"], rng),
        "pose": _shuffled(axes["poses"], rng),
        "expression": _shuffled(axes["expressions"], rng),
        "camera": _shuffled(axes["cameras"], rng),
        "lighting": _shuffled(axes["lighting"], rng),
        "setting": _shuffled(axes["settings"], rng),
        "wardrobe": _shuffled(_weighted_wardrobes(axes["wardrobes"]), rng),
    }
    seen: set[tuple[str, ...]] = set()
    wardrobe_index = 0
    attempts = 0
    allow_repeated_variants = brief.get("allow_repeated_variants", False)
    while True:
        variant: dict[str, Any] = {
            key: rng.choice(items)
            for key, items in values.items()
            if key != "wardrobe"
        }
        variant["wardrobe"] = values["wardrobe"][wardrobe_index % len(values["wardrobe"])]
        identity = (
            variant["framing"],
            variant["pose"],
            variant["expression"],
            variant["camera"],
            variant["lighting"],
            variant["setting"],
            variant["wardrobe"]["key"],
        )
        if allow_repeated_variants or identity not in seen:
            if not allow_repeated_variants:
                seen.add(identity)
            wardrobe_index += 1
            yield {
                **{key: value for key, value in variant.items() if key != "wardrobe"},
                "wardrobe_key": variant["wardrobe"]["key"],
                "wardrobe": variant["wardrobe"]["text"],
            }
        attempts += 1
        if attempts > 1_000_000:
            raise ValueError("The variation axes cannot produce enough unique candidates.")


def _appearance_text(brief: dict[str, Any]) -> str:
    appearance = brief["appearance"]
    return ", ".join(
        appearance[field] for field in ("face", "hair", "skin", "body", "distinctive_marks")
    )


def _prompt(brief: dict[str, Any], variant: dict[str, str]) -> str:
    return ", ".join(
        (
            brief["trigger"],
            f"{brief['adult_age']}-year-old adult woman",
            _appearance_text(brief),
            variant["framing"],
            variant["pose"],
            variant["expression"],
            variant["wardrobe"],
            variant["setting"],
            variant["lighting"],
            variant["camera"],
            brief.get("rendering", "photorealistic natural skin texture"),
        )
    )


def _draft_caption(brief: dict[str, Any], variant: dict[str, str]) -> str:
    # This is only a draft.  A person must make it match what the image actually shows.
    return ", ".join(
        (
            brief["trigger"],
            f"{brief['adult_age']}-year-old adult woman",
            _appearance_text(brief),
            variant["framing"],
            variant["pose"],
            variant["expression"],
            variant["wardrobe"],
            variant["setting"],
        )
    )


def create_plan(
    workspace: Path,
    *,
    count: int = 50,
    plan_seed: int = 20260715,
    generation_config: dict[str, Any] | None = None,
) -> list[str]:
    """Create deterministic candidate folders and Comfy API payloads."""
    workspace = workspace.resolve()
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 1000:
        raise ValueError("count must be an integer from 1 to 1000.")
    if (
        isinstance(plan_seed, bool)
        or not isinstance(plan_seed, int)
        or not 0 <= plan_seed <= MAX_SEED
    ):
        raise ValueError(f"plan_seed must be between 0 and {MAX_SEED}.")

    brief = _load_brief(workspace)
    requested_generation = generation_config or {
        "defaults": "standard",
        "loras": [],
    }
    resolved_generation = resolve_generation_config(requested_generation)
    if (workspace / "plan.json").exists():
        raise ValueError("plan.json already exists. Start a new workspace for a new plan.")
    if any((workspace / state / child).exists() for state in REVIEW_STATES for child in os.listdir(workspace / state)):
        raise ValueError("The workspace already has candidates. Start a new workspace for a new plan.")

    seed_rng = random.Random(plan_seed ^ 0x4C4941)
    variants = _variant_stream(brief, plan_seed)
    created_at = _now()
    candidate_ids: list[str] = []
    manifest: list[dict[str, Any]] = []

    for number in range(1, count + 1):
        candidate_id = f"char-{number:04d}"
        candidate_ids.append(candidate_id)
        variant = next(variants)
        generation_seed = seed_rng.randrange(MAX_SEED + 1)
        prompt = _prompt(brief, variant)
        caption = _draft_caption(brief, variant)
        directory = workspace / "candidates" / candidate_id
        directory.mkdir(parents=True, exist_ok=False)

        record = {
            "schema_version": SCHEMA_VERSION,
            "candidate_id": candidate_id,
            "character_name": brief["character_name"],
            "trigger": brief["trigger"],
            "state": "candidates",
            "plan_seed": plan_seed,
            "generation_seed": generation_seed,
            "generation_config": requested_generation,
            "variant": variant,
            "caption_status": "draft",
            "created_at": created_at,
            "history": [{"state": "candidates", "at": created_at}],
        }
        (directory / "prompt.txt").write_text(prompt + "\n", encoding="utf-8")
        (directory / "caption.txt").write_text(caption + "\n", encoding="utf-8")
        _write_json(directory / "record.json", record)
        _write_json(
            directory / "comfy-payload.json",
            build_job_payload(resolved_generation, prompt, generation_seed),
        )
        manifest.append(
            {
                "candidate_id": candidate_id,
                "path": f"candidates/{candidate_id}",
                "generation_seed": generation_seed,
                "wardrobe": variant["wardrobe_key"],
            }
        )

    _write_json(
        workspace / "plan.json",
        {
            "schema_version": SCHEMA_VERSION,
            "character_name": brief["character_name"],
            "trigger": brief["trigger"],
            "count": count,
            "plan_seed": plan_seed,
            "generation_config": requested_generation,
            "created_at": created_at,
            "candidates": manifest,
        },
    )
    return candidate_ids


def _find_candidate(workspace: Path, candidate_id: str) -> tuple[str, Path]:
    candidate_id = _safe_name(candidate_id, "candidate_id")
    found = [
        (state, workspace.resolve() / state / candidate_id)
        for state in REVIEW_STATES
        if (workspace.resolve() / state / candidate_id).is_dir()
    ]
    if not found:
        raise ValueError(f"Candidate not found: {candidate_id}")
    if len(found) > 1:
        raise ValueError(f"Candidate appears in more than one state: {candidate_id}")
    return found[0]


def _candidate_image(directory: Path) -> Path | None:
    images = sorted(path for path in directory.iterdir() if path.suffix.lower() in IMAGE_EXTENSIONS)
    if len(images) > 1:
        raise ValueError(f"Candidate has more than one image: {directory.name}")
    return images[0] if images else None


def claim_next(workspace: Path, worker: str) -> dict[str, str] | None:
    """Atomically claim one ungenerated candidate for a parallel worker."""
    worker = _safe_name(worker, "worker")
    root = workspace.resolve() / "candidates"
    for directory in sorted(path for path in root.iterdir() if path.is_dir()):
        if _candidate_image(directory) is not None:
            continue
        claim_path = directory / ".claim.json"
        try:
            descriptor = os.open(claim_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            continue
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump({"worker": worker, "claimed_at": _now()}, handle, indent=2)
            handle.write("\n")
        return {
            "candidate_id": directory.name,
            "prompt": str(directory / "prompt.txt"),
            "payload": str(directory / "comfy-payload.json"),
        }
    return None


def release_claim(workspace: Path, candidate_id: str, *, worker: str | None = None) -> None:
    state, directory = _find_candidate(workspace, candidate_id)
    if state != "candidates":
        raise ValueError("Only candidates can have generation claims.")
    claim_path = directory / ".claim.json"
    if not claim_path.exists():
        return
    claim = _read_json(claim_path)
    if worker is not None:
        worker = _safe_name(worker, "worker")
    if worker is not None and claim.get("worker") != worker:
        raise ValueError(f"Candidate is claimed by {claim.get('worker')!r}, not {worker!r}.")
    claim_path.unlink()


def add_image(
    workspace: Path,
    candidate_id: str,
    image_path: Path,
    *,
    job_id: str | None = None,
    worker: str | None = None,
) -> Path:
    """Copy one generated image in and record source provenance."""
    state, directory = _find_candidate(workspace, candidate_id)
    if state != "candidates":
        raise ValueError("Images can only be added before review.")
    source = image_path.resolve()
    if not source.is_file() or source.suffix.lower() not in IMAGE_EXTENSIONS:
        raise ValueError("image_path must be a PNG, JPEG, or WebP file.")
    if _candidate_image(directory) is not None:
        raise ValueError(f"Candidate already has an image: {candidate_id}")

    if worker is not None:
        worker = _safe_name(worker, "worker")
        claim = _read_json(directory / ".claim.json")
        if claim.get("worker") != worker:
            raise ValueError(f"Candidate is claimed by {claim.get('worker')!r}, not {worker!r}.")

    destination = directory / f"image{source.suffix.lower()}"
    shutil.copy2(source, destination)
    digest = hashlib.sha256(destination.read_bytes()).hexdigest()
    provenance = {
        "schema_version": SCHEMA_VERSION,
        "candidate_id": candidate_id,
        "source_filename": source.name,
        "sha256": digest,
        "bytes": destination.stat().st_size,
        "job_id": job_id,
        "worker": worker,
        "added_at": _now(),
    }
    _write_json(directory / "provenance.json", provenance)
    (directory / ".claim.json").unlink(missing_ok=True)
    return destination


def finalize_caption(workspace: Path, candidate_id: str, caption: str) -> Path:
    """Replace the draft with a factual, human-reviewed caption."""
    if not isinstance(caption, str) or not caption.strip():
        raise ValueError("caption must be a non-empty string.")
    caption = caption.strip()
    _, directory = _find_candidate(workspace, candidate_id)
    path = directory / "caption.txt"
    path.write_text(caption + "\n", encoding="utf-8")
    record = _read_json(directory / "record.json")
    record["caption_status"] = "final"
    record["caption_updated_at"] = _now()
    _write_json(directory / "record.json", record)
    return path


def decide(workspace: Path, candidate_id: str, decision: str) -> Path:
    """Move one generated candidate to approved, rejected, or holdout."""
    if decision not in {"approved", "rejected", "holdout"}:
        raise ValueError("decision must be approved, rejected, or holdout.")
    state, source = _find_candidate(workspace, candidate_id)
    if state != "candidates":
        raise ValueError(f"Candidate is already in {state}: {candidate_id}")
    if _candidate_image(source) is None:
        raise ValueError("Review requires a generated image.")
    destination = workspace.resolve() / decision / candidate_id
    if destination.exists():
        raise ValueError(f"Review destination already exists: {destination}")
    (source / ".claim.json").unlink(missing_ok=True)
    record = _read_json(source / "record.json")
    record["state"] = decision
    record.setdefault("history", []).append({"state": decision, "at": _now()})
    _write_json(source / "record.json", record)
    os.replace(source, destination)
    return destination


def review_interactive(workspace: Path, *, input_fn=input, print_fn=print) -> dict[str, int]:
    """Review generated candidates in a small terminal loop."""
    workspace = workspace.resolve()
    choices = {"a": "approved", "r": "rejected", "h": "holdout"}
    reviewed = {"approved": 0, "rejected": 0, "holdout": 0}
    directories = sorted(path for path in (workspace / "candidates").iterdir() if path.is_dir())
    for directory in directories:
        image = _candidate_image(directory)
        if image is None:
            continue
        record = _read_json(directory / "record.json")
        print_fn(f"\n{directory.name}")
        print_fn(f"Image: {image}")
        print_fn(f"Prompt: {(directory / 'prompt.txt').read_text(encoding='utf-8').strip()}")
        print_fn(f"Draft caption: {(directory / 'caption.txt').read_text(encoding='utf-8').strip()}")
        print_fn(f"Variant: {json.dumps(record['variant'], ensure_ascii=False)}")
        while True:
            answer = input_fn("[a]pprove, [r]eject, [h]oldout, [s]kip, [q]uit: ").strip().lower()
            if answer in choices:
                decision = choices[answer]
                decide(workspace, directory.name, decision)
                reviewed[decision] += 1
                break
            if answer == "s":
                break
            if answer == "q":
                return reviewed
            print_fn("Please enter a, r, h, s, or q.")
    return reviewed


def workspace_status(workspace: Path) -> dict[str, int]:
    workspace = workspace.resolve()
    result: dict[str, int] = {}
    for state in REVIEW_STATES:
        root = workspace / state
        result[state] = len([path for path in root.iterdir() if path.is_dir()])
    result["generated_waiting_review"] = len(
        [
            path
            for path in (workspace / "candidates").iterdir()
            if path.is_dir() and _candidate_image(path) is not None
        ]
    )
    result["claimed"] = len(list((workspace / "candidates").glob("*/.claim.json")))
    return result
