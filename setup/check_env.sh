#!/usr/bin/env bash
# Report whether this host satisfies IgniteBench's requirements.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
status=0
check() {
    if "$@" >/dev/null 2>&1; then
        printf '  [OK]   %s\n' "$*"
    else
        printf '  [FAIL] %s\n' "$*"
        status=1
    fi
}

echo "IgniteBench environment check"
echo "  Host : $(. /etc/os-release; echo "${PRETTY_NAME:-unknown}") / $(uname -m)"
echo "  User : $(whoami)  (uid $(id -u))"
echo
echo "Requirements:"
check test -r /dev/kvm
check test -w /dev/kvm
check grep -qE 'vmx|svm' /proc/cpuinfo
check command -v curl
check command -v gcc
check command -v mke2fs
check python3 --version
check test -x "$ROOT/assets/bin/firecracker"
check test -s "$ROOT/assets/vmlinux.bin"
check test -s "$ROOT/assets/minrootfs.ext4"
check test -x "$ROOT/assets/docker/docker"

SOCK="${IGNITE_DOCKER_SOCK:-/run/user/$(id -u)/docker.sock}"
if [[ -S "$SOCK" ]]; then
    check "$ROOT/assets/docker/docker" -H "unix://$SOCK" info
else
    echo "  [INFO] No Docker socket at $SOCK -- run setup/start-docker.sh"
fi

echo
if [[ $status -eq 0 ]]; then
    echo "Environment is ready. Run ./run_all.sh"
else
    echo "Some checks failed. See README.md for prerequisites."
fi
exit "$status"
