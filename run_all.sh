#!/usr/bin/env bash
# IgniteBench master entry point: setup -> measure -> plot -> fill -> report.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

PYTHON="$ROOT/.venv/bin/python"
[[ -x "$PYTHON" ]] || PYTHON="$(command -v python3)"

SKIP_BENCH=0
for arg in "$@"; do
    case "$arg" in
        --skip-benchmark) SKIP_BENCH=1 ;;
        -h|--help)
            echo "Usage: ./run_all.sh [--skip-benchmark]"
            echo "  --skip-benchmark  reuse existing results/*.csv and only rebuild figures + PDF"
            exit 0 ;;
        *) echo "Unknown option: $arg" >&2; exit 2 ;;
    esac
done

if [[ ! -x assets/bin/firecracker || ! -s assets/minrootfs.ext4 ]]; then
    echo "[run_all] artifacts missing; running setup first"
    ./setup/setup.sh
fi

if [[ $SKIP_BENCH -eq 0 ]]; then
    echo "[run_all] 1/4 measuring cold starts and RSS"
    "$PYTHON" -m bench.benchmark
else
    echo "[run_all] 1/4 skipped (reusing results/*.csv)"
fi

echo "[run_all] 2/4 generating figures"
"$PYTHON" -m bench.plot

echo "[run_all] 3/4 injecting measured values into the paper"
"$PYTHON" -m bench.fill_report

echo "[run_all] 4/4 compiling the IEEE report"
make -C report

echo
echo "[run_all] done."
echo "  CSV data : $ROOT/results/"
echo "  Figures  : $ROOT/report/figures/"
echo "  Paper    : $ROOT/report/ieee_report.pdf"
