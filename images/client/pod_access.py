"""Resolve a live ComfyUI URL for a Jay-named or fallback Pod."""

from __future__ import annotations

import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse


DEFAULT_LOCAL_PORT = 18188
DEFAULT_REMOTE_PORT = 8188
DEFAULT_SSH_USER = "root"
DEFAULT_SSH_KEY = "~/.ssh/id_ed25519"


class PodAccessError(RuntimeError):
    """The Pod ComfyUI target could not be reached."""


@dataclass(frozen=True)
class SshTarget:
    host: str
    port: int
    user: str
    key: str
    remote_port: int
    local_port: int


@dataclass
class ComfyAccess:
    url: str
    process: subprocess.Popen[Any] | None = None

    def close(self) -> None:
        process = self.process
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def parse_ssh_spec(
    spec: str,
    *,
    local_port: int | None = None,
    env: dict[str, str] | None = None,
) -> SshTarget:
    """Parse ``user@host:port`` (user and port optional) into an SSH target."""
    source = os.environ if env is None else env
    raw = spec.strip()
    if not raw:
        raise PodAccessError("SSH spec cannot be empty.")

    user = (source.get("POD_SSH_USER") or DEFAULT_SSH_USER).strip() or DEFAULT_SSH_USER
    rest = raw
    if "@" in raw:
        user, rest = raw.rsplit("@", 1)
        user = user.strip() or DEFAULT_SSH_USER

    host = rest.strip()
    port = _positive_int(source.get("POD_SSH_PORT"), 22, "POD_SSH_PORT")
    if host.startswith("[") and "]" in host:
        bracket, after = host[1:].split("]", 1)
        host = bracket.strip()
        if after.startswith(":"):
            port = _positive_int(after[1:], port, "SSH port")
    elif ":" in host:
        host, port_text = host.rsplit(":", 1)
        host = host.strip()
        port = _positive_int(port_text, port, "SSH port")

    if not host:
        raise PodAccessError("SSH spec needs a host.")

    tunnel = DEFAULT_LOCAL_PORT if local_port is None else local_port
    if local_port is None:
        tunnel = _positive_int(
            source.get("POD_TUNNEL_PORT"), DEFAULT_LOCAL_PORT, "POD_TUNNEL_PORT"
        )
    elif local_port <= 0:
        raise PodAccessError("POD_TUNNEL_PORT must be a positive integer.")

    return SshTarget(
        host=host,
        port=port,
        user=user,
        key=(source.get("POD_SSH_KEY") or DEFAULT_SSH_KEY).strip() or DEFAULT_SSH_KEY,
        remote_port=_positive_int(
            source.get("POD_COMFY_PORT"), DEFAULT_REMOTE_PORT, "POD_COMFY_PORT"
        ),
        local_port=tunnel,
    )


def ssh_target_from_env(env: dict[str, str] | None = None) -> SshTarget | None:
    """Read the current Jay-named SSH Pod from the environment."""
    source = os.environ if env is None else env
    host = (source.get("POD_SSH_HOST") or "").strip()
    if not host:
        return None
    return SshTarget(
        host=host,
        port=_positive_int(source.get("POD_SSH_PORT"), 22, "POD_SSH_PORT"),
        user=(source.get("POD_SSH_USER") or DEFAULT_SSH_USER).strip() or DEFAULT_SSH_USER,
        key=(source.get("POD_SSH_KEY") or DEFAULT_SSH_KEY).strip() or DEFAULT_SSH_KEY,
        remote_port=_positive_int(
            source.get("POD_COMFY_PORT"), DEFAULT_REMOTE_PORT, "POD_COMFY_PORT"
        ),
        local_port=_positive_int(
            source.get("POD_TUNNEL_PORT"), DEFAULT_LOCAL_PORT, "POD_TUNNEL_PORT"
        ),
    )


def comfy_is_configured(
    explicit_url: str | None,
    env: dict[str, str] | None = None,
    ssh_spec: str | None = None,
) -> bool:
    """Return True when --backend comfy has a URL or an SSH target."""
    if (explicit_url or "").strip() or (ssh_spec or "").strip():
        return True
    source = os.environ if env is None else env
    if (source.get("COMFY_URL") or "").strip():
        return True
    return bool((source.get("POD_SSH_HOST") or "").strip())


def build_ssh_tunnel_command(target: SshTarget) -> list[str]:
    """Return the ssh command that forwards local ComfyUI to the Pod."""
    command = [
        "ssh",
        "-N",
        "-L",
        f"{target.local_port}:127.0.0.1:{target.remote_port}",
        "-o",
        "ExitOnForwardFailure=yes",
        "-o",
        "BatchMode=yes",
        "-o",
        "ServerAliveInterval=30",
        "-o",
        "ServerAliveCountMax=3",
        "-p",
        str(target.port),
        f"{target.user}@{target.host}",
    ]
    key = os.path.expanduser(target.key)
    if key:
        command[2:2] = ["-i", key]
    return command


def ensure_comfy_access(
    explicit_url: str | None = None,
    *,
    ssh_spec: str | None = None,
    tunnel_port: int | None = None,
    env: dict[str, str] | None = None,
    opener: Any = urllib.request.urlopen,
    popen: Any = subprocess.Popen,
    sleep: Any = time.sleep,
) -> ComfyAccess:
    """Return a reachable ComfyUI URL, opening an SSH tunnel when needed."""
    source = os.environ if env is None else env
    url = (explicit_url or source.get("COMFY_URL") or "").strip()
    if (ssh_spec or "").strip():
        target = parse_ssh_spec(ssh_spec, local_port=tunnel_port, env=source)
    else:
        target = ssh_target_from_env(source)
        if target is not None and tunnel_port is not None:
            if tunnel_port <= 0:
                raise PodAccessError("POD_TUNNEL_PORT must be a positive integer.")
            target = SshTarget(
                host=target.host,
                port=target.port,
                user=target.user,
                key=target.key,
                remote_port=target.remote_port,
                local_port=tunnel_port,
            )

    if url and not _is_localhost_url(url) and not (ssh_spec or "").strip():
        wait_for_comfy(url, opener=opener, sleep=sleep)
        return ComfyAccess(url=url)

    if target is not None:
        local_url = url or f"http://127.0.0.1:{target.local_port}"
        if comfy_is_healthy(local_url, opener=opener):
            return ComfyAccess(url=local_url)
        process = start_ssh_tunnel(target, popen=popen)
        try:
            wait_for_comfy(local_url, opener=opener, sleep=sleep)
        except Exception:
            _stop_process(process)
            raise
        return ComfyAccess(url=local_url, process=process)

    if url:
        wait_for_comfy(url, opener=opener, sleep=sleep)
        return ComfyAccess(url=url)

    raise PodAccessError(
        "The Comfy backend needs --comfy-url, COMFY_URL, --ssh, or POD_SSH_HOST."
    )


def start_ssh_tunnel(target: SshTarget, *, popen: Any = subprocess.Popen) -> Any:
    """Open a local port to the Pod's ComfyUI."""
    if _port_is_open("127.0.0.1", target.local_port):
        raise PodAccessError(
            f"Local port {target.local_port} is already in use, and ComfyUI is "
            "not answering there. Stop the other process or set POD_TUNNEL_PORT."
        )
    command = build_ssh_tunnel_command(target)
    try:
        return popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    except OSError as error:
        raise PodAccessError(f"Could not start the SSH tunnel: {error}") from error


def comfy_is_healthy(url: str, *, opener: Any = urllib.request.urlopen) -> bool:
    try:
        with opener(_system_stats_url(url), timeout=3) as response:
            return getattr(response, "status", 200) == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def wait_for_comfy(
    url: str,
    *,
    timeout: float = 30,
    opener: Any = urllib.request.urlopen,
    sleep: Any = time.sleep,
) -> None:
    """Wait until ComfyUI answers /system_stats."""
    deadline = time.monotonic() + timeout
    last_error = "no response"
    while time.monotonic() < deadline:
        try:
            with opener(_system_stats_url(url), timeout=3) as response:
                if getattr(response, "status", 200) == 200:
                    return
                last_error = f"HTTP {getattr(response, 'status', '?')}"
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            last_error = str(error.reason if isinstance(error, urllib.error.URLError) else error)
        sleep(0.4)
    raise PodAccessError(f"ComfyUI did not answer at {url}: {last_error}")


def _system_stats_url(base_url: str) -> str:
    return base_url.rstrip("/") + "/system_stats"


def _is_localhost_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def _positive_int(raw: str | None, default: int, field: str) -> int:
    if raw is None or not str(raw).strip():
        return default
    try:
        value = int(str(raw).strip())
    except ValueError as error:
        raise PodAccessError(f"{field} must be an integer.") from error
    if value <= 0:
        raise PodAccessError(f"{field} must be a positive integer.")
    return value


def _port_is_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.4):
            return True
    except OSError:
        return False


def _stop_process(process: Any) -> None:
    if process is None or getattr(process, "poll", lambda: 0)() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except Exception:
        kill = getattr(process, "kill", None)
        if kill is not None:
            kill()
