#!/usr/bin/env bash
# IgniteBench setup: fetch and install every runtime artifact.
#
# Idempotent: re-running only replaces files whose version changed.  No root
# privileges are required as long as the user can access /dev/kvm and has
# subuid/subgid ranges (standard on Ubuntu desktop installations).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ASSETS="$ROOT/assets"
DL="${TMPDIR:-/tmp}/ignitebench-downloads"
FC_VERSION="${FC_VERSION:-v1.18.0}"
DOCKER_VERSION="${DOCKER_VERSION:-28.5.1}"
ROOTLESSKIT_VERSION="${ROOTLESSKIT_VERSION:-v3.4.0}"
SLIRP_VERSION="${SLIRP_VERSION:-v1.3.8}"
ARCH="$(uname -m)"

log() { printf '\033[1;34m[setup]\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31m[setup] ERROR:\033[0m %s\n' "$*" >&2; exit 1; }

fetch() {
    local url="$1" dest="$2"
    if [[ -s "$dest" ]]; then
        log "cached $(basename "$dest")"
        return
    fi
    log "downloading $(basename "$dest")"
    curl -fsSL --retry 3 --retry-delay 2 -o "$dest" "$url" \
        || fail "could not fetch $url"
}

case "$ARCH" in
    x86_64|amd64) FC_ARCH="x86_64" ;;
    aarch64|arm64) FC_ARCH="aarch64" ;;
    *) fail "unsupported architecture: $ARCH" ;;
esac

mkdir -p "$ASSETS/bin" "$ASSETS/docker" "$ASSETS/rootless" "$ASSETS/tex" \
         "$ROOT/results" "$ROOT/report/figures" "$DL"

# --------------------------------------------------------------------------- #
log "checking prerequisites"
command -v curl >/dev/null || fail "curl is required"
[[ -r /dev/kvm && -w /dev/kvm ]] || fail "/dev/kvm is not accessible to $(whoami)"
command -v gcc >/dev/null || fail "gcc is required to build the minimal rootfs"
command -v mke2fs >/dev/null || fail "mke2fs is required (package e2fsprogs)"
grep -q "^$(whoami):" /etc/subuid 2>/dev/null \
    || fail "no subuid range for $(whoami) (needed by rootless Docker)"

# --------------------------------------------------------------------------- #
log "installing Firecracker $FC_VERSION ($FC_ARCH)"
fetch "https://github.com/firecracker-microvm/firecracker/releases/download/${FC_VERSION}/firecracker-${FC_VERSION}-${FC_ARCH}.tgz" \
      "$DL/firecracker.tgz"
rm -rf "$ASSETS/release-${FC_VERSION}-${FC_ARCH}"
tar xzf "$DL/firecracker.tgz" -C "$ASSETS"
install -m 0755 \
    "$ASSETS/release-${FC_VERSION}-${FC_ARCH}/firecracker-${FC_VERSION}-${FC_ARCH}" \
    "$ASSETS/bin/firecracker"
if [[ -f "$ASSETS/release-${FC_VERSION}-${FC_ARCH}/jailer-${FC_VERSION}-${FC_ARCH}" ]]; then
    install -m 0755 \
        "$ASSETS/release-${FC_VERSION}-${FC_ARCH}/jailer-${FC_VERSION}-${FC_ARCH}" \
        "$ASSETS/bin/jailer"
fi

# --------------------------------------------------------------------------- #
log "installing kernel and building the minimal rootfs"
fetch "https://s3.amazonaws.com/spec.ccfc.min/img/hello/kernel/hello-vmlinux.bin" \
      "$ASSETS/vmlinux.bin"

BUILD="$DL/minroot"
mkdir -p "$BUILD/dev"
gcc -static -Os -o "$BUILD/init" "$ROOT/setup/init.c"
strip "$BUILD/init" 2>/dev/null || true
mke2fs -q -t ext4 -b 1024 -L ignitebench -d "$BUILD" -F "$ASSETS/minrootfs.ext4" 16M

# --------------------------------------------------------------------------- #
log "installing Docker Engine $DOCKER_VERSION (static binaries)"
fetch "https://download.docker.com/linux/static/stable/${FC_ARCH}/docker-${DOCKER_VERSION}.tgz" \
      "$DL/docker.tgz"
rm -rf "$ASSETS/docker"
mkdir -p "$ASSETS/docker"
tar xzf "$DL/docker.tgz" -C "$ASSETS/docker" --strip-components=1

log "installing rootlesskit $ROOTLESSKIT_VERSION and slirp4netns $SLIRP_VERSION"
fetch "https://github.com/rootless-containers/rootlesskit/releases/download/${ROOTLESSKIT_VERSION}/rootlesskit-${FC_ARCH}.tar.gz" \
      "$DL/rootlesskit.tgz"
fetch "https://github.com/rootless-containers/slirp4netns/releases/download/${SLIRP_VERSION}/slirp4netns-${FC_ARCH}" \
      "$DL/slirp4netns"
rm -rf "$ASSETS/rootless"
mkdir -p "$ASSETS/rootless"
tar xzf "$DL/rootlesskit.tgz" -C "$ASSETS/rootless"
install -m 0755 "$DL/slirp4netns" "$ASSETS/rootless/slirp4netns"
chmod +x "$ASSETS/rootless/"* "$ASSETS/docker/"*

# --------------------------------------------------------------------------- #
log "creating Python environment with matplotlib"
if [[ ! -x "$ROOT/.venv/bin/python" ]]; then
    python3 -m venv --system-site-packages "$ROOT/.venv"
fi
"$ROOT/.venv/bin/pip" install --quiet --upgrade pip >/dev/null 2>&1 || true
"$ROOT/.venv/bin/pip" install --quiet matplotlib

# --------------------------------------------------------------------------- #
log "installing standalone LaTeX engine (Tectonic)"
if [[ ! -x "$ASSETS/tex/tectonic" ]]; then
    fetch "https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.17.0/tectonic-0.17.0-x86_64-unknown-linux-gnu.tar.gz" \
          "$DL/tectonic.tgz"
    tar xzf "$DL/tectonic.tgz" -C "$ASSETS/tex"
    chmod +x "$ASSETS/tex/tectonic"
fi

# --------------------------------------------------------------------------- #
log "starting the Docker daemon (if needed)"
if [[ ! -S "${IGNITE_DOCKER_SOCK:-/run/user/$(id -u)/docker.sock}" ]]; then
    "$ROOT/setup/start-docker.sh"
fi

log "pulling alpine:latest"
export PATH="$ASSETS/docker:$ASSETS/rootless:$PATH"
export DOCKER_HOST="unix://${IGNITE_DOCKER_SOCK:-/run/user/$(id -u)/docker.sock}"
"$ASSETS/docker/docker" pull alpine:latest

log "verifying artifacts"
"$ASSETS/bin/firecracker" --version | head -1
"$ASSETS/docker/docker" --version
"$ROOT/.venv/bin/python" -c 'import matplotlib; print("matplotlib", matplotlib.__version__)'

cat <<EOF

$(printf '\033[1;32mIgniteBench setup complete.\033[0m')
  Artifacts : $ASSETS
  Next step : ./run_all.sh
  Or step by step:
      python3 -m bench.benchmark
      python3 -m bench.plot
      python3 -m bench.fill_report
      make -C report
EOF
