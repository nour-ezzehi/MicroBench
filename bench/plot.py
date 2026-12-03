#!/usr/bin/env python3
"""Turn IgniteBench CSV results into IEEE-ready figures.

Reads ``results/cold_start.csv`` and ``results/rss.csv`` and writes two
vector figures (plus PNG previews) into ``report/figures/``:

* ``cold_start.pdf``     -- box plot of 20 cold starts, with p95 and the
                            Agache et al. (NSDI '20) 125 ms target line.
* ``rss_5_instances.pdf`` -- stacked RSS breakdown for 5 instances, showing
                            the fixed Docker daemon cost separately.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from . import config  # noqa: E402


COLORS = {"docker": "#4C72B0", "firecracker": "#C44E52"}
LABELS = {"docker": "Docker\ncontainer", "firecracker": "Firecracker\nmicroVM"}


def _load_csv(path: Path) -> list[dict]:
    if not path.exists():
        raise SystemExit(f"Missing {path}. Run the benchmark first.")
    with path.open(newline="") as fh:
        return list(csv.DictReader(fh))


def _setup_style() -> None:
    plt.rcParams.update(
        {
            "font.family": "serif",
            "font.size": 9,
            "axes.titlesize": 10,
            "axes.labelsize": 9,
            "xtick.labelsize": 8,
            "ytick.labelsize": 8,
            "legend.fontsize": 8,
            "figure.dpi": 200,
            "savefig.dpi": 200,
            "savefig.bbox": "tight",
            "axes.grid": True,
            "grid.alpha": 0.3,
            "grid.linestyle": "--",
        }
    )


def _save(fig: plt.Figure, name: str) -> None:
    for ext in ("pdf", "png"):
        fig.savefig(config.FIGURES / f"{name}.{ext}")
    plt.close(fig)
    print(f"  wrote {config.FIGURES / (name + '.pdf')}")


def plot_cold_start(rows: list[dict]) -> None:
    """Figure 1: latency distribution for both runtimes."""
    data = {
        runtime: [float(r["latency_ms"]) for r in rows if r["runtime"] == runtime]
        for runtime in ("docker", "firecracker")
    }
    for runtime, values in data.items():
        if not values:
            raise SystemExit(f"No cold-start samples for {runtime}")

    fig, ax = plt.subplots(figsize=(3.45, 2.65))
    box = ax.boxplot(
        [data["docker"], data["firecracker"]],
        widths=0.52,
        showfliers=False,
        patch_artist=True,
        medianprops={"color": "black", "linewidth": 1.2},
        whiskerprops={"color": "black", "linewidth": 0.9},
        capprops={"color": "black", "linewidth": 0.9},
        boxprops={"linewidth": 0.9, "color": "black"},
    )
    for patch, runtime in zip(box["boxes"], ("docker", "firecracker")):
        patch.set_facecolor(COLORS[runtime])
        patch.set_alpha(0.35)

    # Overlay all raw samples and mark p95 with triangles.
    for pos, runtime in enumerate(("docker", "firecracker"), start=1):
        values = data[runtime]
        x = pos + 0.06 * (pos * 2 - 3)
        ax.scatter(
            [x] * len(values),
            values,
            s=9,
            color=COLORS[runtime],
            alpha=0.75,
            zorder=3,
            linewidths=0,
        )
        p95 = sorted(values)[int(0.95 * (len(values) - 1))]
        ax.scatter([x], [p95], marker="v", s=38, color="black", zorder=4)
        ax.annotate(
            f"p95 {p95:.0f}",
            (x, p95),
            textcoords="offset points",
            xytext=(8, 10),
            fontsize=7,
        )

    ax.set_xticks([1, 2])
    ax.set_xticklabels([LABELS["docker"], LABELS["firecracker"]])
    ax.axhline(
        125,
        color="#555555",
        linestyle=":",
        linewidth=1.1,
        label="NSDI '20 target: 125 ms",
    )
    ax.set_ylabel("Cold-start latency (ms)")
    ax.set_title("Figure 1: Boot-to-ready latency, 20 sequential runs")
    ax.set_axisbelow(True)
    ax.legend(loc="upper left", frameon=False, fontsize=7)
    fig.tight_layout()
    _save(fig, "cold_start")


def plot_rss(rows: list[dict]) -> None:
    """Figure 2: RSS of 5 idle instances, split into fixed and per-instance."""
    daemon = 0.0
    per_inst = {"docker": 0.0, "firecracker": 0.0}
    for row in rows:
        runtime = row["runtime"]
        rss_mib = float(row["rss_kb"]) / 1024
        if row["scope"] == "fixed_daemon":
            daemon += rss_mib
        else:
            per_inst[runtime] += rss_mib

    runtimes = ("docker", "firecracker")
    per_values = [per_inst[r] for r in runtimes]
    fixed_values = [daemon, 0.0]
    totals = [f + p for f, p in zip(fixed_values, per_values)]

    fig, ax = plt.subplots(figsize=(3.45, 2.65))
    x = range(len(runtimes))
    ax.bar(x, fixed_values, width=0.55, color="#888888")
    ax.bar(
        x,
        per_values,
        bottom=fixed_values,
        width=0.55,
        color=[COLORS[r] for r in runtimes],
    )
    for i, total in enumerate(totals):
        ax.text(i, total + max(totals) * 0.02, f"{total:.0f} MiB", ha="center", fontsize=8)
    # Direct labels are clearer than a legend for a two-segment stack.
    ax.text(
        0,
        fixed_values[0] / 2,
        f"daemon\n{fixed_values[0]:.0f} MiB",
        ha="center",
        va="center",
        fontsize=7,
    )
    ax.text(
        0,
        fixed_values[0] + per_values[0] / 2,
        f"5 × per-instance\n{per_values[0]:.0f} MiB",
        ha="center",
        va="center",
        fontsize=7,
    )
    ax.text(
        1,
        per_values[1] / 2,
        f"5 × VMM\n{per_values[1]:.0f} MiB",
        ha="center",
        va="center",
        fontsize=7,
        color="white",
    )
    ax.set_xticks(list(x))
    ax.set_xticklabels([LABELS[r] for r in runtimes])
    ax.set_ylabel("Resident set size (MiB)")
    ax.set_title("Figure 2: RSS for 5 idle instances")
    ax.set_ylim(0, max(totals) * 1.18)
    ax.set_axisbelow(True)
    fig.text(
        0.5,
        -0.02,
        "Note: KVM guest RAM is not counted in the Firecracker VMM RSS.",
        ha="center",
        fontsize=6.5,
    )
    fig.tight_layout()
    _save(fig, "rss_5_instances")


def main() -> int:
    config.ensure_dirs()
    _setup_style()
    print("Generating figures...")
    plot_cold_start(_load_csv(config.RESULTS / "cold_start.csv"))
    plot_rss(_load_csv(config.RESULTS / "rss.csv"))
    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
