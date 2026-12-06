#!/usr/bin/env python3
"""Generate one Moody Krea 2 image on the Pod."""

from __future__ import annotations

import argparse
import base64
import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Any

import requests


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from client.direct_comfy import DirectComfyError, generate_direct  # noqa: E402
from client.generation_config import resolve_generation_config  # noqa: E402
from client.pod_access import (  # noqa: E402
    PodAccessError,
    comfy_is_configured,
    ensure_comfy_access,
)
from client.workflow_builder import build_job_payload  # noqa: E402


POLL_SECONDS = 3


def parse_lora_argument(value: str) -> str | dict[str, Any]:
    """Parse ``alias``, ``alias@strength``, or ``file:path@strength``."""
    value = value.strip()
    if not value:
        raise argparse.ArgumentTypeError("LoRA aliases cannot be empty.")
    is_file = value.startswith("file:")
    if "@" not in value:
        if is_file:
            raise argparse.ArgumentTypeError(
                "Raw LoRA files require a strength: file:path.safetensors@0.6"
            )
        return value
    name, raw_strength = value.rsplit("@", 1)
    name = name.strip()
    if not name or not raw_strength.strip():
        raise argparse.ArgumentTypeError(
            "Use --lora alias, alias@strength, or file:path.safetensors@strength."
        )
    try:
        strength = float(raw_strength)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            f"LoRA strength must be a number: {raw_strength}"
        ) from error
    if not math.isfinite(strength):
        raise argparse.ArgumentTypeError("LoRA strength must be finite.")
    if is_file:
        filename = name.removeprefix("file:").strip()
        if not filename:
            raise argparse.ArgumentTypeError("Raw LoRA file paths cannot be empty.")
        return {"file": filename, "strength": strength}
    return {"use": name, "strength": strength}


def resolved_stack_text(generation: dict[str, Any]) -> str:
    """Return a compact, ordered description of a resolved LoRA stack."""
    loras = generation.get("loras") or []
    if not loras:
        return "(none)"
    return " -> ".join(
        f"{item.get('use') or item['file']}@{item['strength']:g}" for item in loras
    )


def print_resolved_generation(generation: dict[str, Any]) -> None:
    settings = generation["settings"]
    print(
        f"Resolved: {settings['width']}x{settings['height']}, "
        f"{settings['steps']} steps, "
        f"{settings['sampler_name']}/{settings['scheduler']}, "
        f"checkpoint={generation.get('checkpoint') or 'moody'}, "
        f"defaults={generation['defaults']}"
    )
    print(f"Checkpoint file: {settings['unet']}")
    print(f"LoRAs: {resolved_stack_text(generation)}")
    for warning in generation.get("warnings") or []:
        print(f"Warning: {warning}")


def resolve_backend(
    requested: str,
    comfy_url: str | None,
    ssh_spec: str | None = None,
) -> str:
    """Confirm the Pod ComfyUI target is configured."""
    if not comfy_is_configured(comfy_url, ssh_spec=ssh_spec):
        raise ValueError(
            "The Pod needs --comfy-url, COMFY_URL, --ssh, or POD_SSH_HOST."
        )
    return "comfy"


def add_backend_arguments(parser: argparse.ArgumentParser) -> None:
    """Add Pod connection flags."""
    parser.add_argument(
        "--backend",
        choices=("comfy",),
        default="comfy",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--pod",
        action="store_const",
        const="comfy",
        dest="backend",
        help="Send this job to the Pod in .env",
    )
    parser.add_argument(
        "--comfy-url",
        help="Direct ComfyUI URL; overrides COMFY_URL from the environment",
    )
    parser.add_argument(
        "--ssh",
        dest="ssh_spec",
        metavar="USER@HOST:PORT",
        help="Pin this request to one Pod SSH target; default --pod still uses .env",
    )
    parser.add_argument(
        "--tunnel-port",
        type=int,
        help="Local SSH tunnel port. Give each parallel generate.py its own.",
    )


def add_checkpoint_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the Moody default / Cutie override flags."""
    parser.add_argument(
        "--checkpoint",
        choices=("moody", "cutie"),
        default="moody",
        help="UNET checkpoint. Moody is the default. Cutie is the [content label removed] override",
    )
    parser.add_argument(
        "--cutie",
        action="store_const",
        const="cutie",
        dest="checkpoint",
        help="Same as --checkpoint cutie",
    )


def load_project_dotenv() -> None:
    """Load the repo .env if it exists."""
    load_dotenv(ROOT / ".env")


def load_dotenv(path: Path) -> None:
    """Load the small KEY=value .env format used by this project."""
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line.removeprefix("export ").lstrip()
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


def available_path(directory: Path, filename: str) -> Path:
    """Return a safe path without overwriting an earlier generation."""
    candidate = directory / Path(filename).name
    if not candidate.exists():
        return candidate

    stem = candidate.stem
    suffix = candidate.suffix
    counter = 2
    while True:
        candidate = directory / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def save_images(output: dict[str, Any], output_dir: Path) -> list[Path]:
    """Save base64 or S3 URL images returned by worker-comfyui."""
    output_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []

    images = output.get("images") or []
    if not images and output.get("message"):
        images = [
            {
                "filename": "Krea2_Moody.png",
                "type": "base64",
                "data": output["message"],
            }
        ]

    for index, image in enumerate(images):
        filename = image.get("filename") or f"Krea2_Moody_{index + 1}.png"
        destination = available_path(output_dir, filename)
        data = image.get("data") or ""

        if image.get("type") == "s3_url" or data.startswith(("http://", "https://")):
            response = requests.get(data, timeout=120)
            response.raise_for_status()
            destination.write_bytes(response.content)
        else:
            if "," in data:
                data = data.split(",", 1)[1]
            destination.write_bytes(base64.b64decode(data, validate=True))

        saved.append(destination)

    return saved


def read_prompt(args: argparse.Namespace) -> str:
    """Resolve prompt text from exactly one supported CLI source."""
    if args.prompt_file is not None:
        return args.prompt_file.read_text(encoding="utf-8").strip()
    return (args.prompt or "").strip()


def main() -> int:
    load_project_dotenv()

    parser = argparse.ArgumentParser(
        description="Generate one Moody Krea 2 image through RunPod."
    )
    prompt_group = parser.add_mutually_exclusive_group(required=True)
    prompt_group.add_argument("--prompt", help="Prompt text")
    prompt_group.add_argument(
        "--prompt-file",
        type=Path,
        help="Read the prompt from a UTF-8 text file",
    )
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument(
        "--lora",
        action="append",
        default=[],
        type=parse_lora_argument,
        metavar="ALIAS[@STRENGTH]|file:PATH@STRENGTH",
        help="Add an alias or raw LoRA file in order; repeat for a stack",
    )
    parser.add_argument(
        "--defaults",
        choices=("standard", "none"),
        default="standard",
        help="Use the normal settings, or start with no default LoRAs",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Resolve and print the generation without submitting it",
    )
    parser.add_argument("--timeout", type=int, default=900, help="Maximum wait time")
    parser.add_argument("--out", type=Path, default=ROOT / "output")
    add_backend_arguments(parser)
    add_checkpoint_arguments(parser)
    args = parser.parse_args()

    try:
        prompt = read_prompt(args)
    except (OSError, UnicodeError) as error:
        print(f"Could not read prompt: {error}")
        return 1
    if not prompt:
        print("Prompt cannot be empty.")
        return 1

    try:
        generation = resolve_generation_config(
            {
                "defaults": args.defaults,
                "loras": args.lora,
                "checkpoint": args.checkpoint,
            },
            prompt=prompt,
        )
        payload = build_job_payload(
            generation,
            prompt,
            seed=args.seed,
        )
    except ValueError as error:
        print(f"Invalid request: {error}")
        return 1

    print_resolved_generation(generation)
    if args.dry_run:
        return 0

    comfy_url = (args.comfy_url or os.getenv("COMFY_URL") or "").strip() or None
    try:
        backend = resolve_backend(args.backend, comfy_url, args.ssh_spec)
    except ValueError as error:
        print(f"Invalid request: {error}")
        return 1

    started_at = time.monotonic()
    access = None

    def show_status(status: str, elapsed: float) -> None:
        elapsed_seconds = int(elapsed)
        print(
            f"\r[{elapsed_seconds // 60:02d}:{elapsed_seconds % 60:02d}] "
            f"{status:<12}",
            end="",
            flush=True,
        )

    try:
        access = ensure_comfy_access(
            comfy_url,
            ssh_spec=args.ssh_spec,
            tunnel_port=args.tunnel_port,
        )
        print(
            f"Submitting {generation['settings']['width']}x"
            f"{generation['settings']['height']} "
            f"Moody Krea 2 generation to the Pod "
            f"({generation['settings']['sampler_name']}, "
            f"{generation['settings']['steps']} steps)...",
            flush=True,
        )
        prompt_id, output = generate_direct(
            base_url=access.url,
            workflow=payload["input"]["workflow"],
            timeout=args.timeout,
            status_callback=show_status,
        )
        print(f"\nComfy prompt: {prompt_id}")
        paths = save_images(output, args.out)
        if not paths:
            print("ComfyUI completed the prompt but returned no images.")
            return 1
        for path in paths:
            print(f"Saved: {path}")
        print(f"Completed in {int(time.monotonic() - started_at)} seconds.")
        return 0
    except KeyboardInterrupt:
        print("\nStopping local polling. The Comfy prompt was not cancelled.")
        return 130
    except (
        DirectComfyError,
        PodAccessError,
        KeyError,
        OSError,
        requests.RequestException,
    ) as error:
        print(f"\nPod error: {error}")
        return 1
    finally:
        if access is not None:
            access.close()


if __name__ == "__main__":
    raise SystemExit(main())
