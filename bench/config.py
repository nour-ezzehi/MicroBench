"""Central configuration for IgniteBench.

All paths are derived from the repository root so the scripts work no matter
where the repository is checked out.  Values that depend on the host (Docker
socket, number of iterations) can be overridden with environment variables.
"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
RESULTS = ROOT / "results"
FIGURES = ROOT / "report" / "figures"

# Runtime artifacts (installed by setup/setup.sh).
FIRECRACKER_BIN = ASSETS / "bin" / "firecracker"
KERNEL_IMAGE = ASSETS / "vmlinux.bin"
ROOTFS_IMAGE = ASSETS / "minrootfs.ext4"
DOCKER_BIN = ASSETS / "docker" / "docker"

# Guest configuration: one vCPU and 128 MiB RAM for both runtimes.
VCPUS = int(os.environ.get("IGNITE_VCPUS", "1"))
MEM_MIB = int(os.environ.get("IGNITE_MEM_MIB", "128"))

# Protocol.
ITERATIONS = int(os.environ.get("IGNITE_ITERATIONS", "20"))
WARMUP = int(os.environ.get("IGNITE_WARMUP", "2"))
N_INSTANCES = int(os.environ.get("IGNITE_INSTANCES", "5"))
BOOT_TIMEOUT_S = float(os.environ.get("IGNITE_BOOT_TIMEOUT", "20"))
SETTLE_S = float(os.environ.get("IGNITE_SETTLE", "1.0"))

# Ready signal emitted by the minimal guest init to the Firecracker serial port.
READY_TOKEN = "IGNITE-BENCH-READY"

# Docker image used for the (identical) boot-to-init-ready workload.
DOCKER_IMAGE = os.environ.get("IGNITE_DOCKER_IMAGE", "alpine:latest")

# Rootless Docker socket.  Set IGNITE_DOCKER_SOCK to override (e.g. for a
# system-wide daemon at /var/run/docker.sock).
DOCKER_SOCK = Path(
    os.environ.get("IGNITE_DOCKER_SOCK", f"/run/user/{os.getuid()}/docker.sock")
)


def ensure_dirs() -> None:
    """Create all output directories used by the benchmark and plotting."""
    for directory in (RESULTS, FIGURES, ASSETS):
        directory.mkdir(parents=True, exist_ok=True)
