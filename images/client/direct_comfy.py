"""Small direct-ComfyUI transport used when Serverless cannot dispatch."""

from __future__ import annotations

import time
import uuid
from typing import Any, Callable
from urllib.parse import urlencode, urljoin

import requests


class DirectComfyError(RuntimeError):
    """A direct ComfyUI request failed or returned an invalid result."""


def endpoint(base_url: str, path: str) -> str:
    """Join a ComfyUI base URL and API path without losing proxy prefixes."""
    return urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))


def _history_error(entry: dict[str, Any]) -> str | None:
    status = entry.get("status")
    if not isinstance(status, dict) or status.get("status_str") != "error":
        return None
    messages = status.get("messages")
    return str(messages if messages is not None else status)


def _output_images(entry: dict[str, Any], base_url: str) -> list[dict[str, str]]:
    outputs = entry.get("outputs")
    if not isinstance(outputs, dict):
        return []

    images: list[dict[str, str]] = []
    for output in outputs.values():
        if not isinstance(output, dict):
            continue
        for descriptor in output.get("images", []):
            if not isinstance(descriptor, dict):
                continue
            filename = descriptor.get("filename")
            if not isinstance(filename, str) or not filename:
                continue
            query = urlencode(
                {
                    "filename": filename,
                    "subfolder": str(descriptor.get("subfolder", "")),
                    "type": str(descriptor.get("type", "output")),
                }
            )
            images.append(
                {
                    "filename": filename,
                    "type": "url",
                    "data": f"{endpoint(base_url, 'view')}?{query}",
                }
            )
    return images


def generate_direct(
    *,
    base_url: str,
    workflow: dict[str, Any],
    timeout: float,
    poll_seconds: float = 2.0,
    session: Any = requests,
    status_callback: Callable[[str, float], None] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Submit one workflow to ComfyUI and return RunPod-shaped image output."""
    if not base_url.strip():
        raise DirectComfyError("Direct ComfyUI URL cannot be empty.")
    if timeout <= 0 or poll_seconds <= 0:
        raise DirectComfyError("Timeout and poll interval must be positive.")

    response = session.post(
        endpoint(base_url, "prompt"),
        json={"prompt": workflow, "client_id": f"krea-client-{uuid.uuid4()}"},
        timeout=60,
    )
    response.raise_for_status()
    body = response.json()
    prompt_id = body.get("prompt_id")
    if not isinstance(prompt_id, str) or not prompt_id:
        raise DirectComfyError(f"ComfyUI did not return a prompt id: {body}")

    started_at = time.monotonic()
    while time.monotonic() - started_at < timeout:
        elapsed = time.monotonic() - started_at
        if status_callback is not None:
            status_callback("IN_PROGRESS", elapsed)

        history_response = session.get(
            endpoint(base_url, f"history/{prompt_id}"), timeout=60
        )
        history_response.raise_for_status()
        history = history_response.json()
        if not isinstance(history, dict):
            raise DirectComfyError("ComfyUI history response was not a JSON object.")
        entry = history.get(prompt_id)
        if isinstance(entry, dict):
            error = _history_error(entry)
            if error:
                raise DirectComfyError(f"ComfyUI execution failed: {error}")
            images = _output_images(entry, base_url)
            if images:
                return prompt_id, {"images": images}

        time.sleep(poll_seconds)

    raise DirectComfyError(
        f"Timed out after {int(timeout)} seconds. Comfy prompt {prompt_id} was not "
        "cancelled and may still finish on the Pod."
    )
