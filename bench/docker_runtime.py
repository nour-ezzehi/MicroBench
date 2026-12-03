"""Docker container lifecycle and cold-start timing.

The workload is intentionally identical in spirit to the Firecracker one:
boot to an init-ready signal.  ``docker run`` launches Alpine with a shell
whose first command writes a marker file onto a bind mount; observing that
marker is the stop trigger.  The timer starts just before spawning the Docker
CLI, so the measured value includes the CLI -> dockerd -> containerd -> shim
-> runc -> container-init path.
"""

from __future__ import annotations

import os
import subprocess
import time
import uuid
from pathlib import Path

from . import config


class DockerGuest:
    """One Docker container instance."""

    def __init__(
        self,
        index: int,
        work_root: Path,
        docker_bin: Path = config.DOCKER_BIN,
        sock: Path = config.DOCKER_SOCK,
        image: str = config.DOCKER_IMAGE,
    ) -> None:
        self.index = index
        self.docker_bin = docker_bin
        self.sock = sock
        self.image = image
        self.workdir = work_root / f"docker-{uuid.uuid4().hex[:12]}"
        self.marker = self.workdir / "flag"
        self.name = f"igbench-{uuid.uuid4().hex[:12]}"
        self.container_id: str | None = None

    def _docker(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(self.docker_bin), "-H", f"unix://{self.sock}", *args],
            check=check,
            capture_output=True,
            text=True,
        )

    # ------------------------------------------------------------------ #
    def boot(self, timeout: float = config.BOOT_TIMEOUT_S) -> float:
        """Start the container and return cold-start latency in milliseconds."""
        self.workdir.mkdir(parents=True, exist_ok=True)
        # Rootless containers run as a mapped UID; make the bind mount writable.
        os.chmod(self.workdir, 0o777)
        self.marker.unlink(missing_ok=True)

        start = time.perf_counter()
        result = self._docker(
            "run",
            "-d",
            "--name",
            self.name,
            "-v",
            f"{self.workdir}:/ready",
            self.image,
            "sh",
            "-c",
            "echo READY > /ready/flag; sleep 600",
        )
        self.container_id = result.stdout.strip()

        deadline = start + timeout
        while time.monotonic() < deadline:
            if self.marker.exists():
                return (time.perf_counter() - start) * 1000.0
            time.sleep(0.002)
        self.stop()
        raise TimeoutError(f"container #{self.index} never produced its ready marker")

    # ------------------------------------------------------------------ #
    @property
    def container_pid(self) -> int:
        """Host PID of the container's init process (from docker inspect)."""
        out = self._docker("inspect", "-f", "{{.State.Pid}}", self.name).stdout.strip()
        return int(out)

    def shim_pid(self) -> int | None:
        """PID of the containerd-shim process associated with this container."""
        from .utils import find_pids_by_cmd

        if not self.container_id:
            return None
        pids = find_pids_by_cmd(self.container_id)
        return pids[0] if pids else None

    def stop(self) -> None:
        """Remove the container and its temporary files."""
        if self.name:
            self._docker("rm", "-f", self.name, check=False)
        import shutil

        shutil.rmtree(self.workdir, ignore_errors=True)
