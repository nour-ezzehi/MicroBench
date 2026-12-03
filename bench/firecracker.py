"""Firecracker microVM lifecycle and cold-start timing.

A microVM is launched by spawning the Firecracker VMM process, configuring it
through its HTTP API over a Unix socket, and issuing ``InstanceStart``.  The
guest runs a tiny static ``init`` that writes ``IGNITE-BENCH-READY`` to the
serial console as its very first action; that token is our stop trigger.
"""

from __future__ import annotations

import shutil
import subprocess
import time
import uuid
from pathlib import Path

from . import config
from .utils import unix_request, wait_for_socket


class FirecrackerGuest:
    """One Firecracker microVM instance."""

    def __init__(
        self,
        index: int,
        work_root: Path,
        kernel: Path = config.KERNEL_IMAGE,
        rootfs: Path = config.ROOTFS_IMAGE,
        binary: Path = config.FIRECRACKER_BIN,
        vcpus: int = config.VCPUS,
        mem_mib: int = config.MEM_MIB,
    ) -> None:
        self.index = index
        self.binary = binary
        self.kernel = kernel
        self.rootfs = rootfs
        self.vcpus = vcpus
        self.mem_mib = mem_mib
        self.workdir = work_root / f"fc-{uuid.uuid4().hex[:12]}"
        self.sock = self.workdir / "api.sock"
        self.serial_path = self.workdir / "serial.log"
        self._serial = None
        self.proc: subprocess.Popen | None = None

    # ------------------------------------------------------------------ #
    def boot(self, timeout: float = config.BOOT_TIMEOUT_S) -> float:
        """Start the microVM and return cold-start latency in milliseconds."""
        self.workdir.mkdir(parents=True, exist_ok=True)
        self._serial = self.serial_path.open("ab")

        start = time.perf_counter()
        self.proc = subprocess.Popen(
            [str(self.binary), "--api-sock", str(self.sock)],
            stdout=self._serial,
            stderr=subprocess.STDOUT,
        )

        try:
            wait_for_socket(self.sock, timeout=5.0)
            unix_request(
                self.sock,
                "PUT",
                "/boot-source",
                {
                    "kernel_image_path": str(self.kernel),
                    "boot_args": (
                        "console=ttyS0 reboot=k panic=1 pci=off init=/init"
                    ),
                },
            )
            unix_request(
                self.sock,
                "PUT",
                "/machine-config",
                {"vcpu_count": self.vcpus, "mem_size_mib": self.mem_mib},
            )
            unix_request(
                self.sock,
                "PUT",
                "/drives/rootfs",
                {
                    "drive_id": "rootfs",
                    "path_on_host": str(self.rootfs),
                    "is_root_device": True,
                    "is_read_only": False,
                },
            )
            unix_request(
                self.sock, "PUT", "/actions", {"action_type": "InstanceStart"}
            )

            deadline = start + timeout
            while time.monotonic() < deadline:
                if self.proc.poll() is not None:
                    raise RuntimeError(
                        f"Firecracker exited early (code {self.proc.returncode}): "
                        f"{self.serial_path.read_text(errors='replace')[:2000]}"
                    )
                if config.READY_TOKEN in self.serial_path.read_text(errors="replace"):
                    return (time.perf_counter() - start) * 1000.0
                time.sleep(0.002)
        except Exception:
            self.stop()
            raise
        raise TimeoutError(
            f"microVM #{self.index} did not emit the ready token in {timeout}s; "
            f"serial tail: {self.serial_path.read_text(errors='replace')[-400:]}"
        )

    # ------------------------------------------------------------------ #
    def stop(self) -> None:
        """Shut down the microVM and remove its temporary files."""
        if self.proc is not None:
            if self.sock.exists() and self.proc.poll() is None:
                try:
                    unix_request(self.sock, "PUT", "/actions", {"action_type": "InstanceHalt"})
                except Exception:
                    pass
            if self.proc.poll() is None:
                self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
            self.proc = None
        if self._serial is not None:
            self._serial.close()
            self._serial = None
        shutil.rmtree(self.workdir, ignore_errors=True)
