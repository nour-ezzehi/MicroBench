#!/usr/bin/env python3
"""IgniteBench master benchmark driver.

Runs, sequentially:

1. the cold-start loop (20 measured iterations per runtime, 2 warm-up runs),
2. the 5-instance RSS test for Docker and then Firecracker,
3. raw CSV export and a machine-readable summary.

Usage::

    python3 bench/benchmark.py                 # everything
    python3 bench/benchmark.py --only cold     # only cold start
    python3 bench/benchmark.py --only rss      # only RSS
    python3 bench/benchmark.py --iterations 30 --instances 5
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import config
from .docker_runtime import DockerGuest
from .firecracker import FirecrackerGuest
from .utils import find_pids_by_exe, read_rss_kb, summarise

COLD_CSV = config.RESULTS / "cold_start.csv"
RSS_CSV = config.RESULTS / "rss.csv"
SUMMARY_CSV = config.RESULTS / "summary.csv"
TESTBED_JSON = config.RESULTS / "testbed.json"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _append_csv(path: Path, header: list[str], rows: list[list]) -> None:
    """Write a header once, then append rows so partial results survive errors."""
    new = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="") as fh:
        writer = csv.writer(fh)
        if new:
            writer.writerow(header)
        writer.writerows(rows)


def _reset_outputs() -> None:
    config.ensure_dirs()
    for path in (COLD_CSV, RSS_CSV, SUMMARY_CSV, TESTBED_JSON):
        path.unlink(missing_ok=True)


def collect_testbed() -> dict:
    """Gather the host facts needed for the paper's testbed table."""
    cpu = "unknown"
    try:
        cpuinfo = Path("/proc/cpuinfo").read_text()
        match = re.search(r"^model name\s*:\s*(.+)$", cpuinfo, re.MULTILINE)
        if match:
            cpu = match.group(1).strip()
    except OSError:
        pass

    ram_gib = 0.0
    try:
        meminfo = Path("/proc/meminfo").read_text()
        match = re.search(r"^MemTotal:\s+(\d+) kB", meminfo, re.MULTILINE)
        if match:
            ram_gib = round(int(match.group(1)) / 1024 / 1024, 1)
    except OSError:
        pass

    pretty_name = "unknown"
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("PRETTY_NAME="):
                pretty_name = line.split("=", 1)[1].strip().strip('"')
                break
    except OSError:
        pass

    def version(binary: Path, pattern: str) -> str:
        try:
            out = subprocess.run(
                [str(binary), "--version"], capture_output=True, text=True, timeout=10
            )
            match = re.search(pattern, out.stdout + out.stderr)
            return match.group(1) if match else "unknown"
        except (OSError, subprocess.SubprocessError):
            return "unknown"

    facts = {
        "cpu_model": cpu,
        "ram_gib": ram_gib,
        "host_os": pretty_name,
        "kernel_release": platform.release(),
        "docker_version": version(config.DOCKER_BIN, r"Docker version\s+([\d.]+)"),
        "firecracker_version": version(
            config.FIRECRACKER_BIN, r"Firecracker v?([\d.]+)"
        ),
        "guest_kernel": "4.14.55 (Amazon Linux, Firecracker hello kernel)",
        "docker_socket": str(config.DOCKER_SOCK),
        "storage_driver": "vfs (rootless)",
        "iterations": config.ITERATIONS,
        "warmup": config.WARMUP,
        "instances": config.N_INSTANCES,
        "guest_vcpus": config.VCPUS,
        "guest_mem_mib": config.MEM_MIB,
    }
    TESTBED_JSON.write_text(json.dumps(facts, indent=2) + "\n")
    return facts


def _assert_ready() -> None:
    """Fail early with an actionable message if an artifact is missing."""
    missing = [
        p
        for p in (
            config.FIRECRACKER_BIN,
            config.KERNEL_IMAGE,
            config.ROOTFS_IMAGE,
            config.DOCKER_BIN,
        )
        if not p.exists()
    ]
    if missing:
        raise SystemExit(
            "Missing runtime artifacts: "
            + ", ".join(str(p) for p in missing)
            + "\nRun ./setup/setup.sh first."
        )
    if not config.DOCKER_SOCK.exists():
        raise SystemExit(
            f"Docker socket {config.DOCKER_SOCK} is missing. Start a Docker daemon "
            "(see README.md) or set IGNITE_DOCKER_SOCK."
        )


# --------------------------------------------------------------------------- #
# Phase 1: cold start
# --------------------------------------------------------------------------- #
def run_cold(runtime: str, iterations: int, warmup: int, work_root: Path) -> list[float]:
    """Run sequential cold starts; return the measured (post warm-up) latencies."""
    results: list[float] = []
    print(f"\n[cold-start] {runtime}: {warmup} warm-up + {iterations} measured runs")
    for i in range(warmup + iterations):
        guest = (
            DockerGuest(i, work_root)
            if runtime == "docker"
            else FirecrackerGuest(i, work_root)
        )
        label = "warm-up" if i < warmup else "measured"
        try:
            ms = guest.boot()
        finally:
            guest.stop()
        if i >= warmup:
            results.append(ms)
            _append_csv(
                COLD_CSV,
                ["runtime", "iteration", "latency_ms"],
                [[runtime, len(results), round(ms, 3)]],
            )
        print(f"  {label:8s} run {i + 1:2d}/{warmup + iterations}: {ms:8.2f} ms")
    return results


# --------------------------------------------------------------------------- #
# Phase 2: RSS of N concurrent idle instances
# --------------------------------------------------------------------------- #
def run_rss(runtime: str, count: int, work_root: Path, settle: float) -> dict:
    """Spawn ``count`` idle instances and sample their RSS from /proc."""
    print(f"\n[RSS] {runtime}: spawning {count} idle instances")
    guests = []
    for i in range(count):
        if runtime == "docker":
            guests.append(DockerGuest(i, work_root))
        else:
            # Concurrent VMs get their own rootfs copy to avoid sharing a
            # writable image; copies are made before any timing starts.
            rootfs_copy = work_root / f"rootfs-{i}.ext4"
            if not rootfs_copy.exists():
                shutil.copy2(config.ROOTFS_IMAGE, rootfs_copy)
            guests.append(FirecrackerGuest(i, work_root, rootfs=rootfs_copy))
    rows: list[list] = []
    try:
        for guest in guests:
            guest.boot()
        print(f"  all {count} instances ready; settling {settle:.1f}s")
        time.sleep(settle)

        daemon_kb = 0
        per_instance_kb = 0
        if runtime == "docker":
            # Fixed host daemon cost: dockerd + containerd.
            for exe in ("dockerd", "containerd"):
                for pid in find_pids_by_exe(exe):
                    rss = read_rss_kb(pid)
                    daemon_kb += rss
                    rows.append(
                        [runtime, count, pid, exe, rss, "fixed_daemon"]
                    )
            # Per-container cost: the container's init process + its shim.
            for guest in guests:
                pid = guest.container_pid
                rss = read_rss_kb(pid)
                per_instance_kb += rss
                rows.append([runtime, count, pid, "container-init", rss, "per_instance"])
                shim = guest.shim_pid()
                if shim is not None:
                    shim_rss = read_rss_kb(shim)
                    per_instance_kb += shim_rss
                    rows.append(
                        [runtime, count, shim, "containerd-shim", shim_rss, "per_instance"]
                    )
        else:
            # Firecracker: the VMM processes are the per-instance cost.
            for guest in guests:
                if guest.proc is None:
                    continue
                rss = read_rss_kb(guest.proc.pid)
                per_instance_kb += rss
                rows.append(
                    [runtime, count, guest.proc.pid, "firecracker-vmm", rss, "per_instance"]
                )

        _append_csv(
            RSS_CSV,
            ["runtime", "instances", "pid", "process", "rss_kb", "scope"],
            rows,
        )
        return {
            "runtime": runtime,
            "instances": count,
            "daemon_rss_mib": daemon_kb / 1024,
            "per_instance_rss_mib": per_instance_kb / 1024 / count,
            "total_rss_mib": (daemon_kb + per_instance_kb) / 1024,
        }
    finally:
        for guest in guests:
            guest.stop()


# --------------------------------------------------------------------------- #
# Summary
# --------------------------------------------------------------------------- #
def write_summary(
    cold: dict[str, list[float]], rss: dict[str, dict]
) -> dict[str, dict]:
    """Write summary.csv and return the same data as a nested dict."""
    combined: dict[str, dict] = {}
    for runtime in ("docker", "firecracker"):
        entry = summarise(cold[runtime])
        entry.update(rss[runtime])
        combined[runtime] = entry

    header = [
        "runtime",
        "n",
        "median_ms",
        "p95_ms",
        "std_ms",
        "min_ms",
        "max_ms",
        "total_rss_5_mib",
        "daemon_rss_mib",
        "per_instance_rss_mib",
    ]
    rows = [
        [
            runtime,
            d["n"],
            round(d["median_ms"], 2),
            round(d["p95_ms"], 2),
            round(d["std_ms"], 2),
            round(d["min_ms"], 2),
            round(d["max_ms"], 2),
            round(d["total_rss_mib"], 2),
            round(d["daemon_rss_mib"], 2),
            round(d["per_instance_rss_mib"], 2),
        ]
        for runtime, d in combined.items()
    ]
    with SUMMARY_CSV.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)
    (config.RESULTS / "summary.json").write_text(json.dumps(combined, indent=2) + "\n")
    print(f"\n[summary] written to {SUMMARY_CSV}")
    return combined


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=["cold", "rss", "all"], default="all")
    parser.add_argument("--iterations", type=int, default=config.ITERATIONS)
    parser.add_argument("--warmup", type=int, default=config.WARMUP)
    parser.add_argument("--instances", type=int, default=config.N_INSTANCES)
    parser.add_argument("--settle", type=float, default=config.SETTLE_S)
    parser.add_argument(
        "--keep", action="store_true", help="keep existing CSVs (append instead of reset)"
    )
    args = parser.parse_args()

    config.ensure_dirs()
    if not args.keep:
        _reset_outputs()

    # Individual phases do not need every artifact, but the full run does.
    if args.only == "all":
        _assert_ready()
    collect_testbed()

    work_root = Path(tempfile.mkdtemp(prefix="igbench-"))
    # Rootless containers need to traverse this directory to reach bind mounts.
    work_root.chmod(0o755)
    cold: dict[str, list[float]] = {"docker": [], "firecracker": []}
    rss: dict[str, dict] = {
        "docker": {
            "daemon_rss_mib": 0.0,
            "per_instance_rss_mib": 0.0,
            "total_rss_mib": 0.0,
        },
        "firecracker": {
            "daemon_rss_mib": 0.0,
            "per_instance_rss_mib": 0.0,
            "total_rss_mib": 0.0,
        },
    }
    try:
        if args.only in ("cold", "all"):
            for runtime in ("docker", "firecracker"):
                cold[runtime] = run_cold(runtime, args.iterations, args.warmup, work_root)

        if args.only in ("rss", "all"):
            for runtime in ("docker", "firecracker"):
                rss[runtime] = run_rss(runtime, args.instances, work_root, args.settle)

        if args.only == "all":
            write_summary(cold, rss)
        print("\nIgniteBench measurements complete.")
        print(f"  Raw data: {config.RESULTS}")
        print("  Next: python3 bench/plot.py")
    finally:
        shutil.rmtree(work_root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
