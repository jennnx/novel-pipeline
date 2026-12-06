"""Resolve explicit ordered LoRA requests against the live Krea 2 catalog."""

from __future__ import annotations

import json
import math
from copy import deepcopy
from pathlib import Path, PurePosixPath
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULTS_PATH = ROOT / "config" / "generation_defaults.json"
CATALOG_PATH = ROOT / "config" / "lora_catalog.json"
CHECKPOINTS_PATH = ROOT / "config" / "checkpoints.json"
DEFAULTS_MODES = {"standard", "none"}
SETTING_FIELDS = {
    "unet",
    "workflow_variant",
    "clip",
    "clip_type",
    "vae",
    "unet_weight_dtype",
    "width",
    "height",
    "steps",
    "cfg",
    "sampler_name",
    "scheduler",
    "denoise",
    "filename_prefix",
}


def _load_object(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ValueError(f"Could not read {label} {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise ValueError(
            f"{label.capitalize()} is not valid JSON: {path}: {error.msg}"
        ) from error
    if not isinstance(value, dict):
        raise ValueError(f"{label.capitalize()} must contain a JSON object: {path}")
    if value.get("schema_version") != 1:
        raise ValueError(f"{label.capitalize()} schema_version must be 1: {path}")
    return value


def load_generation_defaults(path: Path = DEFAULTS_PATH) -> dict[str, Any]:
    """Load the standard model, sampler, and foundation-LoRA defaults."""
    defaults = _load_object(path, "generation defaults")
    if not isinstance(defaults.get("settings"), dict):
        raise ValueError("Generation defaults field 'settings' must be an object.")
    unknown_settings = sorted(set(defaults["settings"]) - SETTING_FIELDS)
    if unknown_settings:
        raise ValueError(
            "Generation defaults field 'settings' has unknown fields: "
            + ", ".join(unknown_settings)
            + "."
        )
    if not isinstance(defaults.get("loras"), list):
        raise ValueError("Generation defaults field 'loras' must be a list.")
    return defaults


def load_checkpoints(path: Path = CHECKPOINTS_PATH) -> dict[str, Any]:
    """Load named UNET checkpoints. Moody is the default. Cutie is an override."""
    document = _load_object(path, "checkpoint catalog")
    default_alias = document.get("default")
    catalog = document.get("checkpoints")
    if not isinstance(default_alias, str) or not default_alias.strip():
        raise ValueError("Checkpoint catalog field 'default' must be a non-empty string.")
    if not isinstance(catalog, dict) or not catalog:
        raise ValueError("Checkpoint catalog field 'checkpoints' must be a non-empty object.")
    default_alias = default_alias.strip()
    if default_alias not in catalog:
        raise ValueError(
            f"Checkpoint catalog default '{default_alias}' is not a listed checkpoint."
        )
    cleaned: dict[str, dict[str, str]] = {}
    for alias, entry in catalog.items():
        if not isinstance(alias, str) or not alias.strip() or alias != alias.strip():
            raise ValueError("Checkpoint aliases must be non-empty trimmed strings.")
        if not isinstance(entry, dict):
            raise ValueError(f"Checkpoint catalog entry '{alias}' must be an object.")
        filename = entry.get("file")
        prefix = entry.get("filename_prefix")
        if not isinstance(filename, str) or not filename.strip():
            raise ValueError(f"Checkpoint catalog entry '{alias}'.file must be a non-empty string.")
        if not isinstance(prefix, str) or not prefix.strip():
            raise ValueError(
                f"Checkpoint catalog entry '{alias}'.filename_prefix must be a non-empty string."
            )
        cleaned[alias] = {
            "file": filename.strip(),
            "filename_prefix": prefix.strip(),
        }
    return {"default": default_alias, "checkpoints": cleaned}


def load_lora_catalog(path: Path = CATALOG_PATH) -> dict[str, dict[str, Any]]:
    """Load atomic LoRA aliases and their ordinary strengths."""
    document = _load_object(path, "LoRA catalog")
    catalog = document.get("loras")
    if not isinstance(catalog, dict):
        raise ValueError("LoRA catalog field 'loras' must be an object.")
    for alias, entry in catalog.items():
        if not isinstance(alias, str) or not alias.strip() or alias != alias.strip():
            raise ValueError("LoRA catalog aliases must be non-empty trimmed strings.")
        if not isinstance(entry, dict):
            raise ValueError(f"LoRA catalog entry '{alias}' must be an object.")
        _safe_lora_file(entry.get("file"), f"LoRA catalog entry '{alias}'.file")
        _finite_number(entry.get("strength"), f"LoRA catalog entry '{alias}'.strength")
    return catalog


def _finite_number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a number.")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{field} must be finite.")
    return result


def _safe_lora_file(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string.")
    filename = value.strip()
    if "\\" in filename or any(ord(character) < 32 for character in filename):
        raise ValueError(f"{field} must use a safe relative POSIX path.")
    path = PurePosixPath(filename)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError(f"{field} must use a safe relative POSIX path.")
    if path.suffix.lower() != ".safetensors":
        raise ValueError(f"{field} must name a .safetensors file.")
    return path.as_posix()


def _resolve_lora_entry(
    item: Any,
    *,
    field: str,
    catalog: dict[str, dict[str, Any]],
    source: str,
) -> dict[str, Any]:
    if isinstance(item, str):
        item = {"use": item}
    if not isinstance(item, dict):
        raise ValueError(f"{field} must be an alias string or an object.")

    allowed = {"use", "file", "strength"}
    unknown = sorted(set(item) - allowed)
    if unknown:
        raise ValueError(f"{field} has unknown fields: {', '.join(unknown)}.")
    has_alias = "use" in item
    has_file = "file" in item
    if has_alias == has_file:
        raise ValueError(f"{field} must contain exactly one of 'use' or 'file'.")

    if has_alias:
        alias = item.get("use")
        if not isinstance(alias, str) or not alias.strip():
            raise ValueError(f"{field}.use must be a non-empty string.")
        alias = alias.strip()
        if alias not in catalog:
            choices = ", ".join(sorted(catalog))
            raise ValueError(f"Unknown LoRA alias '{alias}'. Available aliases: {choices}.")
        catalog_entry = catalog[alias]
        filename = _safe_lora_file(catalog_entry["file"], f"catalog '{alias}'.file")
        strength_value = item.get("strength", catalog_entry["strength"])
    else:
        alias = None
        filename = _safe_lora_file(item.get("file"), f"{field}.file")
        if "strength" not in item:
            raise ValueError(f"{field}.strength is required for a raw file entry.")
        strength_value = item["strength"]

    strength = _finite_number(strength_value, f"{field}.strength")
    return {"use": alias, "file": filename, "strength": strength, "source": source}


def _catalog_warnings(
    loras: list[dict[str, Any]],
    catalog: dict[str, dict[str, Any]],
    prompt: str | None,
) -> list[str]:
    warnings: list[str] = []
    prompt_folded = prompt.casefold() if isinstance(prompt, str) else None

    for item in loras:
        alias = item.get("use")
        if alias is None:
            continue
        metadata = catalog[alias]
        triggers = metadata.get("triggers", [])
        if prompt_folded is not None and isinstance(triggers, list):
            missing = [
                trigger
                for trigger in triggers
                if isinstance(trigger, str) and trigger.casefold() not in prompt_folded
            ]
            if missing:
                warnings.append(
                    f"'{alias}' prompt is missing suggested trigger(s): "
                    + ", ".join(missing)
                    + "."
                )
    return warnings


def resolve_generation_config(
    request: dict[str, Any] | None = None,
    *,
    prompt: str | None = None,
    defaults_path: Path = DEFAULTS_PATH,
    catalog_path: Path = CATALOG_PATH,
) -> dict[str, Any]:
    """Resolve one caller request while preserving its explicit LoRA order."""
    if request is None:
        request = {}
    if not isinstance(request, dict):
        raise ValueError("Generation request must be a JSON object.")
    allowed = {"defaults", "settings", "loras", "checkpoint"}
    unknown = sorted(set(request) - allowed)
    if unknown:
        raise ValueError(f"Generation request has unknown fields: {', '.join(unknown)}.")

    defaults_mode = request.get("defaults", "standard")
    if defaults_mode not in DEFAULTS_MODES:
        raise ValueError("Generation field 'defaults' must be 'standard' or 'none'.")
    settings_overrides = request.get("settings", {})
    if not isinstance(settings_overrides, dict):
        raise ValueError("Generation field 'settings' must be an object.")
    unknown_settings = sorted(set(settings_overrides) - SETTING_FIELDS)
    if unknown_settings:
        raise ValueError(
            "Generation field 'settings' has unknown fields: "
            + ", ".join(unknown_settings)
            + "."
        )
    requested_loras = request.get("loras", [])
    if not isinstance(requested_loras, list):
        raise ValueError("Generation field 'loras' must be a list.")

    defaults = load_generation_defaults(defaults_path)
    catalog = load_lora_catalog(catalog_path)
    checkpoints = load_checkpoints()
    checkpoint_alias = request.get("checkpoint", checkpoints["default"])
    if not isinstance(checkpoint_alias, str) or not checkpoint_alias.strip():
        raise ValueError("Generation field 'checkpoint' must be a non-empty string.")
    checkpoint_alias = checkpoint_alias.strip()
    if checkpoint_alias not in checkpoints["checkpoints"]:
        choices = ", ".join(sorted(checkpoints["checkpoints"]))
        raise ValueError(
            f"Unknown checkpoint '{checkpoint_alias}'. Available checkpoints: {choices}."
        )
    checkpoint = checkpoints["checkpoints"][checkpoint_alias]
    settings = deepcopy(defaults["settings"])
    settings["unet"] = checkpoint["file"]
    if "filename_prefix" not in settings_overrides:
        settings["filename_prefix"] = checkpoint["filename_prefix"]
    settings.update(deepcopy(settings_overrides))

    pending: list[tuple[Any, str, str]] = []
    if defaults_mode == "standard":
        pending.extend(
            (item, f"defaults.loras[{index}]", "default")
            for index, item in enumerate(defaults["loras"])
        )
    pending.extend(
        (item, f"loras[{index}]", "caller")
        for index, item in enumerate(requested_loras)
    )

    resolved: list[dict[str, Any]] = []
    by_file: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    for item, field, source in pending:
        entry = _resolve_lora_entry(item, field=field, catalog=catalog, source=source)
        existing = by_file.get(entry["file"])
        if existing is not None:
            if (
                existing["source"] == "default"
                and source == "caller"
                and existing["strength"] != entry["strength"]
            ):
                existing["strength"] = entry["strength"]
                existing["source"] = "caller_override"
                warnings.append(
                    f"Caller override changed default LoRA file '{entry['file']}' "
                    f"to strength {entry['strength']:g}."
                )
                continue
            if existing["strength"] != entry["strength"]:
                raise ValueError(
                    f"LoRA file '{entry['file']}' was requested with conflicting "
                    f"caller strengths {existing['strength']:g} and "
                    f"{entry['strength']:g}."
                )
            warnings.append(
                f"Duplicate LoRA file '{entry['file']}' at strength "
                f"{entry['strength']:g} was ignored."
            )
            continue
        by_file[entry["file"]] = entry
        resolved.append(entry)

    warnings.extend(_catalog_warnings(resolved, catalog, prompt))
    return {
        "schema_version": 1,
        "defaults": defaults_mode,
        "checkpoint": checkpoint_alias,
        "settings": settings,
        "loras": resolved,
        "warnings": warnings,
    }
