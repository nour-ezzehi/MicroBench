# IgniteBench

**Environnements d'exécution légers — benchmark Conteneurs vs MicroVMs (Firecracker)**

A reproducible micro-benchmark that compares a Docker container and a
Firecracker microVM on one Linux host with KVM. It measures two things that
matter for serverless platforms:

1. **Cold-start latency** — launch → init-ready signal, 20 sequential runs per
   runtime (2 warm-ups discarded), reporting median, p95 and standard deviation.
2. **Memory footprint** — RSS of 5 concurrent idle instances, with the fixed
   Docker daemon cost (`dockerd` + `containerd`) separated from per-instance
   cost, and the 5 Firecracker VMM processes summed.

Everything — setup, measurement, CSV export, IEEE-ready charts and a 4-page
IEEEtran report — is automated. The whole pipeline is designed to run from a
clean checkout in **under 5 minutes** on a reasonably fast connection.

---

## 1. Host requirements

| Requirement | Why | Check |
|---|---|---|
| Ubuntu Linux (x86-64 or arm64) | Host OS | `cat /etc/os-release` |
| Hardware virtualization (`vmx`/`svm`) | KVM needs it | `grep -oE 'vmx\|svm' /proc/cpuinfo \| head -1` |
| `/dev/kvm` readable + writable by your user | Firecracker runs unprivileged | `test -rw /dev/kvm && echo OK` |
| Docker Engine (or the static binaries installed here) | Container runtime | `docker version` |
| `curl`, `gcc`, `mke2fs`, Python 3 | Setup and plotting | `./setup/check_env.sh` |
| subuid/subgid ranges for your user | Rootless Docker | `cat /etc/subuid` |

**No root password is required.** If a system-wide Docker daemon is already
running, the harness uses it; otherwise `setup/start-docker.sh` starts a
rootless daemon from the downloaded static binaries (vfs storage driver).

LaTeX is optional for measurement; the report is compiled with the standalone
[Tectonic](https://tectonic-typesetting.github.io/) engine downloaded by
`setup/setup.sh`. A normal `pdflatex` + IEEEtran installation also works.

---

## 2. Quick start (from scratch, < 5 min)

```bash
git clone <this-repo> MicroBench && cd MicroBench
chmod +x run_all.sh setup/*.sh
./setup/setup.sh        # downloads Firecracker, kernel, Docker, helpers; builds rootfs; pulls alpine
./run_all.sh            # benchmark -> charts -> fill numbers -> compile PDF
```

That's it. To verify the environment first, run `./setup/check_env.sh`.

### Step-by-step equivalent

```bash
./setup/setup.sh
./setup/check_env.sh
python3 -m bench.benchmark     # 20 cold starts × 2 runtimes + 5-instance RSS test
python3 -m bench.plot          # CSV -> report/figures/*.pdf and *.png
python3 -m bench.fill_report   # results/summary.json -> numeric macros in the paper
make -C report                # report/ieee_report.pdf
```

To rebuild only the figures and the PDF from existing CSVs:

```bash
./run_all.sh --skip-benchmark
```

### Tuning the protocol

```bash
python3 -m bench.benchmark --iterations 30 --instances 5 --warmup 3
# environment equivalents:
IGNITE_ITERATIONS=30 IGNITE_INSTANCES=5 IGNITE_VCPUS=1 IGNITE_MEM_MIB=128 \
  python3 -m bench.benchmark
```

Set `IGNITE_DOCKER_SOCK` to point at a different daemon socket, and
`IGNITE_DOCKER_IMAGE` to change the container image.

---

## 3. Repository structure

```
MicroBench/
├── run_all.sh               # master entry point (setup → measure → plot → report)
├── README.md                # this file
├── setup/
│   ├── setup.sh             # download + build all artifacts, pull alpine, create venv
│   ├── start-docker.sh      # start rootless dockerd if no daemon is reachable
│   ├── check_env.sh         # prerequisite checks
│   └── init.c               # minimal static guest init (prints the ready token)
├── bench/
│   ├── config.py            # paths, guest config, iteration counts
│   ├── utils.py             # /proc RSS, unix-socket HTTP API, statistics
│   ├── firecracker.py       # microVM lifecycle + cold-start timing
│   ├── docker_runtime.py    # container lifecycle + cold-start timing
│   ├── benchmark.py         # master benchmark driver
│   ├── plot.py              # CSV → IEEE-ready figures
│   └── fill_report.py       # measured values → paper macros
├── report/
│   ├── ieee_report.tex      # 4-page IEEEtran paper (numeric macros at top)
│   ├── ieee_report.pdf      # generated PDF
│   ├── Makefile             # tectonic / pdflatex build
│   └── figures/             # generated cold_start + rss_5_instances (pdf/png)
├── results/                 # generated CSV/JSON (raw data)
└── assets/                  # downloaded binaries, kernel, rootfs, .venv, tectonic
```

Only `results/` and `assets/` are generated; the rest is plain text and can be
committed to Git. `.gitignore` excludes the large binaries and build outputs.

---

## 4. Where the outputs appear

| Output | Path |
|---|---|
| Raw cold-start samples | `results/cold_start.csv` — `runtime,iteration,latency_ms` |
| Raw RSS samples | `results/rss.csv` — `runtime,instances,pid,process,rss_kb,scope` |
| Summary metrics | `results/summary.csv`, `results/summary.json` |
| Testbed facts | `results/testbed.json` |
| Figure 1 (cold start) | `report/figures/cold_start.pdf` / `.png` |
| Figure 2 (RSS, 5 instances) | `report/figures/rss_5_instances.pdf` / `.png` |
| IEEE report | `report/ieee_report.pdf` (source: `report/ieee_report.tex`) |

Example summary from the reference host:

```
runtime,n,median_ms,p95_ms,std_ms,total_rss_5_mib,daemon_rss_mib,per_instance_rss_mib
docker,20,109.12,115.18,4.43,187.32,106.25,16.21
firecracker,20,217.30,222.15,5.29,179.88,0.00,35.98
```

Numbers are host-specific; re-run the benchmark on your machine to regenerate
them, then `python3 -m bench.fill_report` updates the paper automatically.

---

## 5. Measurement protocol

**Workload parity.** Both runtimes perform the same minimal task: boot to an
init-ready signal. Firecracker boots a 21 MB Linux 4.14 kernel with a 16 MB
ext4 rootfs whose `/init` is a tiny static binary that writes
`IGNITE-BENCH-READY` to the serial console as its first instruction. Docker
runs `alpine:latest` with `sh -c 'echo READY > /ready/flag; sleep 600'` on a
bind mount. No application logic is timed.

**Cold start.** The timer starts immediately before `docker run` / spawning
the Firecracker VMM (including the 4 API calls) and stops when the marker is
observed. Two warm-up runs are discarded, then 20 measured runs are recorded.
We report the median, linearly interpolated p95, and sample standard deviation.

**Memory.** `VmRSS` is read from `/proc/<pid>/status`. For 5 concurrent idle
containers we add `dockerd` + `containerd` (fixed daemon cost) to the sum of
each container's `sleep` process and its `containerd-shim` (per-instance cost).
For 5 microVMs we sum the RSS of the 5 Firecracker VMM processes. **KVM guest
RAM is not counted**: it is guest memory, not VMM overhead.

**Comparison with Agache et al. (NSDI '20).** Their design targets are
< 125 ms boot and < 5 MiB VMM memory overhead. Our Docker cold starts meet the
latency target, whereas full Firecracker boots do not: we measure a complete
guest-kernel boot rather than the snapshot-restore path used in production.
Similarly, our VMM RSS exceeds 5 MiB partly because the 21 MB kernel image is
mapped while loading the guest. The paper reports this gap explicitly rather
than presenting incomparable numbers as a win.

---

## 6. Troubleshooting

- **`/dev/kvm` permission denied** — add your user to the `kvm` group
  (`sudo usermod -aG kvm $USER`, then log out/in), or use a host where the ACL
  grants your user access.
- **Docker socket missing** — run `./setup/start-docker.sh` and check
  `/tmp/ignitebench-dockerd.log`.
- **`docker: cannot connect to the Docker daemon`** — export
  `DOCKER_HOST=unix:///run/user/$(id -u)/docker.sock` or set
  `IGNITE_DOCKER_SOCK` and restart the benchmark.
- **Firecracker times out** — check that `assets/minrootfs.ext4` exists and
  inspect the per-VM `serial.log` (the harness prints its tail on failure).
- **LaTeX missing** — `make -C report` falls back to `pdflatex` if Tectonic is
  absent; install `texlive` + `IEEEtran` or re-run `setup/setup.sh`.
- **Slow first Firecracker boot** — the first run after a cold page cache is
  slower; the protocol discards two warm-up iterations for this reason.

---

## 7. License and attribution

The benchmark harness is provided for research and teaching use. Firecracker,
Docker, Alpine Linux and the Linux kernel remain under their respective
licenses; `setup/setup.sh` downloads their binaries/artifacts at runtime. If
you use these measurements in a publication, cite Agache et al., *Firecracker:
Light Virtualization for Serverless Applications*, USENIX NSDI 2020, and
include the raw CSVs from `results/` as an artifact.
