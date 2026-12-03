#!/usr/bin/env python3
"""Inject measured values into the IEEE report's numeric macros.

The paper keeps all quantitative claims in ``\\newcommand`` macros at the top
of ``report/ieee_report.tex``.  This script rewrites those definitions from
``results/summary.json`` and ``results/testbed.json`` so the PDF always matches
the raw CSV data.  Nothing else in the paper is modified.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from . import config

REPORT = config.ROOT / "report" / "ieee_report.tex"
SUMMARY = config.RESULTS / "summary.json"
TESTBED = config.RESULTS / "testbed.json"


def main() -> int:
    if not REPORT.exists():
        raise SystemExit(f"Missing {REPORT}")
    if not SUMMARY.exists():
        raise SystemExit(f"Missing {SUMMARY}. Run the benchmark first.")

    summary = json.loads(SUMMARY.read_text())
    testbed = json.loads(TESTBED.read_text()) if TESTBED.exists() else {}
    docker = summary["docker"]
    firecracker = summary["firecracker"]

    values = {
        "HostKernel": str(testbed.get("kernel_release", "unknown")),
        "DockerMedian": f"{docker['median_ms']:.2f}",
        "DockerP": f"{docker['p95_ms']:.2f}",
        "DockerStd": f"{docker['std_ms']:.2f}",
        "FcMedian": f"{firecracker['median_ms']:.2f}",
        "FcP": f"{firecracker['p95_ms']:.2f}",
        "FcStd": f"{firecracker['std_ms']:.2f}",
        "DockerRssTotal": f"{docker['total_rss_mib']:.2f}",
        "DockerRssDaemon": f"{docker['daemon_rss_mib']:.2f}",
        "DockerRssPerInst": f"{docker['per_instance_rss_mib']:.2f}",
        "FcRssTotal": f"{firecracker['total_rss_mib']:.2f}",
        "FcRssPerInst": f"{firecracker['per_instance_rss_mib']:.2f}",
    }

    text = REPORT.read_text()
    for name, value in values.items():
        pattern = rf"(\\newcommand{{\\{name}}}{{)[^}}]*(\}})"
        if not re.search(pattern, text):
            raise SystemExit(f"Macro \\{name} not found in {REPORT}")
        text = re.sub(pattern, lambda m: m.group(1) + value + m.group(2), text)
    REPORT.write_text(text)
    print(f"Updated {len(values)} numeric macros in {REPORT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
