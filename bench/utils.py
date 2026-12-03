"""Small, dependency-free helpers: /proc RSS, unix-socket HTTP, statistics."""

from __future__ import annotations

import json
import math
import os
import socket
import statistics
import time
from pathlib import Path


# --------------------------------------------------------------------------- #
# Statistics
# --------------------------------------------------------------------------- #
def percentile(values: list[float], q: float) -> float:
    """Linear-interpolation percentile (q in [0, 1])."""
    if not values:
        return float("nan")
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = (len(ordered) - 1) * q
    low = math.floor(pos)
    high = math.ceil(pos)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def summarise(values: list[float]) -> dict[str, float]:
    """Return the summary metrics required by the experimental protocol."""
    return {
        "n": len(values),
        "min_ms": min(values),
        "median_ms": statistics.median(values),
        "p95_ms": percentile(values, 0.95),
        "mean_ms": statistics.fmean(values),
        "std_ms": statistics.stdev(values) if len(values) > 1 else 0.0,
        "max_ms": max(values),
    }


# --------------------------------------------------------------------------- #
# /proc helpers
# --------------------------------------------------------------------------- #
def read_rss_kb(pid: int) -> int:
    """Read VmRSS (kB) of a process from /proc/<pid>/status; 0 if it vanished."""
    try:
        text = Path(f"/proc/{pid}/status").read_text()
    except (OSError, UnicodeDecodeError):
        return 0
    for line in text.splitlines():
        if line.startswith("VmRSS:"):
            try:
                return int(line.split()[1])
            except (IndexError, ValueError):
                return 0
    return 0


def pid_exe(pid: int) -> str:
    """Basename of a process' executable, used to identify dockerd/containerd."""
    try:
        return os.path.basename(os.readlink(f"/proc/{pid}/exe"))
    except OSError:
        try:
            return Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")[0].decode(
                errors="replace"
            )
        except OSError:
            return ""


def pid_cmdline(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(
            errors="replace"
        )
    except OSError:
        return ""


def find_pids_by_exe(name: str) -> list[int]:
    """Find all live processes whose executable basename equals ``name``."""
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        if pid_exe(int(entry.name)) == name:
            found.append(int(entry.name))
    return found


def find_pids_by_cmd(substring: str) -> list[int]:
    """Find all live processes whose command line contains ``substring``."""
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        if substring in pid_cmdline(int(entry.name)):
            found.append(int(entry.name))
    return found


# --------------------------------------------------------------------------- #
# Firecracker HTTP API over a Unix domain socket
# --------------------------------------------------------------------------- #
def wait_for_socket(sock_path: Path, timeout: float = 5.0) -> None:
    """Wait until a Unix socket accepts connections."""
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(0.2)
        try:
            sock.connect(str(sock_path))
            sock.close()
            return
        except OSError as exc:
            last_error = exc
            time.sleep(0.01)
        finally:
            sock.close()
    raise TimeoutError(f"socket {sock_path} never became ready: {last_error}")


def unix_request(
    sock_path: Path,
    method: str,
    path: str,
    body: dict | None = None,
    timeout: float = 5.0,
) -> str:
    """Issue an HTTP request over a Unix socket and return the raw response."""
    payload = json.dumps(body).encode() if body is not None else b""
    request = (
        f"{method} {path} HTTP/1.1\r\n"
        "Host: localhost\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(payload)}\r\n"
        "Connection: close\r\n\r\n"
    ).encode() + payload

    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    sock.connect(str(sock_path))
    buffer = b""
    try:
        sock.sendall(request)
        # Firecracker keeps connections alive, so read exactly one response:
        # headers, then Content-Length bytes of body.  Waiting for EOF would
        # needlessly block for the whole socket timeout on every API call.
        while b"\r\n\r\n" not in buffer:
            chunk = sock.recv(4096)
            if not chunk:
                break
            buffer += chunk
        head, _, body = buffer.partition(b"\r\n\r\n")
        content_length = 0
        for line in head.decode(errors="replace").split("\r\n"):
            if line.lower().startswith("content-length:"):
                content_length = int(line.split(":", 1)[1].strip())
        while len(body) < content_length:
            chunk = sock.recv(4096)
            if not chunk:
                break
            body += chunk
    finally:
        sock.close()

    response = (head + b"\r\n\r\n" + body).decode(errors="replace")
    first_line = response.split("\r\n", 1)[0] if response else ""
    try:
        status = int(first_line.split()[1])
    except (IndexError, ValueError):
        status = 0
    if status >= 400:
        raise RuntimeError(f"{method} {path} failed: {first_line} :: {response[-400:]}")
    return response
