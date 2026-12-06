#!/usr/bin/env python3
"""Small interactive terminal app for Moody Krea 2 generations."""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, TextIO

from client.direct_comfy import DirectComfyError, generate_direct
from client.generate import (
    add_backend_arguments,
    add_checkpoint_arguments,
    parse_lora_argument,
    print_resolved_generation,
    resolve_backend,
)
from client.generation_config import resolve_generation_config
from client.pod_access import PodAccessError, ensure_comfy_access
from client.workflow_builder import build_job_payload


ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"
TIMEOUT_SECONDS = 900
POLL_SECONDS = 3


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


def _escape_status(buffer: str) -> str:
    """Classify a partial terminal escape so paste markers can be stripped."""
    if buffer == "\x1b[200~":
        return "paste_start"
    if buffer == "\x1b[201~":
        return "paste_end"
    if buffer in {"\x1b", "\x1b["}:
        return "pending"
    if buffer.startswith("\x1b[") and buffer[-1].isdigit():
        return "pending"
    return "discard"


def collect_prompt_chars(
    chars: Iterable[str],
    echo: Callable[[str], None] | None = None,
) -> str:
    """Assemble a prompt from raw characters without a line-length cap.

    macOS canonical TTY input drops a pasted line after 1024 characters.
    Callers that feed this helper must already be reading outside that mode.
    An empty line submits after content. Blank lines inside a bracketed
    paste are kept. Ctrl+D also submits.
    """
    lines: list[str] = []
    current: list[str] = []
    escape = ""
    in_paste = False
    submitted = False

    def emit(text: str) -> None:
        if echo is not None:
            echo(text)

    def finish_line() -> bool:
        line = "".join(current)
        current.clear()
        if not in_paste and line == "" and lines:
            return True
        lines.append(line)
        return False

    def take_char(ch: str) -> bool:
        if ch == "\x04":
            if current:
                lines.append("".join(current))
                current.clear()
            return True
        if ch in {"\x7f", "\b"}:
            if current:
                current.pop()
                emit("\b \b")
            return False
        if ch == "\r":
            return False
        if ch == "\n":
            emit("\n")
            return finish_line()
        current.append(ch)
        emit(ch)
        return False

    for ch in chars:
        if escape or ch == "\x1b":
            escape += ch
            status = _escape_status(escape)
            if status == "paste_start":
                in_paste = True
                escape = ""
            elif status == "paste_end":
                in_paste = False
                escape = ""
            elif status == "discard":
                escape = ""
            continue
        if take_char(ch):
            submitted = True
            break

    if not submitted and current:
        lines.append("".join(current))
    return "\n".join(lines).strip()


def _iter_tty_chars(stream: TextIO) -> Iterator[str]:
    while True:
        char = stream.read(1)
        if char == "":
            return
        yield char


def _read_tty_prompt(stream: TextIO) -> str:
    """Read an interactive prompt with the 1024-character TTY line cap off."""
    import termios

    fd = stream.fileno()
    old = termios.tcgetattr(fd)
    stdout = sys.stdout
    try:
        new = termios.tcgetattr(fd)
        new[3] &= ~(termios.ICANON | termios.ECHO)
        new[6][termios.VMIN] = 1
        new[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSADRAIN, new)
        stdout.write("\x1b[?2004h> ")
        stdout.flush()

        def echo(text: str) -> None:
            stdout.write(text)
            stdout.flush()

        return collect_prompt_chars(_iter_tty_chars(stream), echo=echo)
    finally:
        try:
            stdout.write("\x1b[?2004l")
            stdout.flush()
        except OSError:
            pass
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def read_prompt(
    stdin: TextIO | None = None,
    print_fn: Callable[..., None] = print,
) -> str:
    """Read a prompt from the terminal or a piped stream.

    Interactive pastes used to die at macOS's 1024-character line cap because
    ``input()`` waits for a whole canonical line. This reader turns that mode
    off, so a long Cmd+V paste is kept.
    """
    stream = sys.stdin if stdin is None else stdin
    print_fn("Moody Krea 2 playground")
    print_fn("Paste or type your prompt. Press Enter on an empty line to submit.\n")

    if hasattr(stream, "isatty") and stream.isatty():
        prompt = _read_tty_prompt(stream)
    else:
        prompt = stream.read().strip()

    if prompt:
        words = len(prompt.split())
        tail = prompt[-60:].replace("\n", " ")
        print_fn(f"Got {len(prompt)} characters ({words} words). Ends with: {tail}")
    return prompt


def resolve_play_generation(
    prompt: str,
    loras: list[str | dict[str, Any]] | None = None,
    defaults: str = "standard",
    checkpoint: str = "moody",
) -> dict[str, Any]:
    """Resolve the live stack for one playground request."""
    return resolve_generation_config(
        {
            "defaults": defaults,
            "loras": list(loras or []),
            "checkpoint": checkpoint,
        },
        prompt=prompt,
    )


def build_payload(
    prompt: str,
    loras: list[str | dict[str, Any]] | None = None,
    defaults: str = "standard",
    checkpoint: str = "moody",
) -> dict[str, Any]:
    """Build the live workflow for one prompt."""
    return build_job_payload(
        resolve_play_generation(
            prompt, loras=loras, defaults=defaults, checkpoint=checkpoint
        ),
        prompt,
    )


def format_elapsed(started_at: float) -> str:
    elapsed = max(0, int(time.monotonic() - started_at))
    minutes, seconds = divmod(elapsed, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def available_path(directory: Path, filename: str) -> Path:
    """Return a path that will not overwrite an earlier generation."""
    candidate = directory / filename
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


def save_images(output: dict[str, Any]) -> list[Path]:
    """Save base64 or URL image results into the project output folder."""
    images = output.get("images") or []
    if not images and output.get("message"):
        images = [
            {
                "filename": "Krea2_Moody_Play.png",
                "type": "base64",
                "data": output["message"],
            }
        ]

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    for index, image in enumerate(images):
        raw_name = image.get("filename") or f"Krea2_Moody_Play_{index + 1}.png"
        filename = Path(raw_name).name
        destination = available_path(OUTPUT_DIR, filename)
        data = image.get("data") or ""

        if image.get("type") == "s3_url" or data.startswith(("http://", "https://")):
            with urllib.request.urlopen(data, timeout=120) as response:
                destination.write_bytes(response.read())
        else:
            if "," in data:
                data = data.split(",", 1)[1]
            destination.write_bytes(base64.b64decode(data))
        saved.append(destination)

    return saved


def _run_comfy_job(
    generation: dict[str, Any],
    payload: dict[str, Any],
    comfy_url: str | None,
) -> int:
    """Submit one playground image to the named Pod's ComfyUI."""
    settings = generation["settings"]
    started_at = time.monotonic()
    access = None

    def show_status(status: str, _elapsed: float) -> None:
        print(
            f"\r[{format_elapsed(started_at)}] {status:<12}",
            end="",
            flush=True,
        )

    try:
        access = ensure_comfy_access(comfy_url)
        print(
            f"\nSubmitting {settings['width']}×{settings['height']} Moody Krea 2 "
            f"image to the Pod…",
            flush=True,
        )
        prompt_id, output = generate_direct(
            base_url=access.url,
            workflow=payload["input"]["workflow"],
            timeout=TIMEOUT_SECONDS,
            status_callback=show_status,
        )
        print()
        print(f"Comfy prompt: {prompt_id}")
        paths = save_images(output)
        if not paths:
            print("ComfyUI completed the job but returned no image.")
            return 1
        print(f"Done in {format_elapsed(started_at)}")
        for path in paths:
            print(f"Saved: {path}")
        return 0
    except KeyboardInterrupt:
        print("\nStopping…")
        print("The Comfy prompt was not cancelled.")
        return 130
    except (DirectComfyError, PodAccessError, KeyError, OSError) as error:
        print(f"\nError: {error}")
        return 1
    finally:
        if access is not None:
            access.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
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
    add_backend_arguments(parser)
    add_checkpoint_arguments(parser)
    args = parser.parse_args(argv)
    load_dotenv(ROOT / ".env")

    comfy_url = (args.comfy_url or os.getenv("COMFY_URL") or "").strip() or None
    try:
        resolve_backend(args.backend, comfy_url)
    except ValueError as error:
        print(f"Invalid request: {error}")
        return 1

    prompt = read_prompt()
    if not prompt:
        print("No prompt entered. Nothing was submitted.")
        return 1

    try:
        generation = resolve_play_generation(
            prompt,
            loras=args.lora,
            defaults=args.defaults,
            checkpoint=args.checkpoint,
        )
        payload = build_job_payload(generation, prompt)
    except ValueError as error:
        print(f"Invalid request: {error}")
        return 1

    print()
    print_resolved_generation(generation)
    return _run_comfy_job(generation, payload, comfy_url)


if __name__ == "__main__":
    raise SystemExit(main())
