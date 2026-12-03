#!/usr/bin/env bash
# Start a Docker daemon for the benchmark.
#
# A system-wide daemon at /var/run/docker.sock is used when available and
# reachable.  Otherwise a rootless daemon is started from the static binaries
# installed by setup.sh, with no sudo required.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ASSETS="$ROOT/assets"
export PATH="$ASSETS/docker:$ASSETS/rootless:$PATH"
SOCK="${IGNITE_DOCKER_SOCK:-/run/user/$(id -u)/docker.sock}"
RUNDIR="$(dirname "$SOCK")"
PIDFILE="$RUNDIR/ignitebench-dockerd.pid"
LOG="${IGNITE_DOCKER_LOG:-/tmp/ignitebench-dockerd.log}"

log() { printf '\033[1;34m[docker]\033[0m %s\n' "$*"; }

daemon_works() {
    local target="$1"
    docker -H "unix://$target" info --format '{{.ServerVersion}}' >/dev/null 2>&1
}

if daemon_works "$SOCK"; then
    log "Docker already running at $SOCK"
    exit 0
fi
if [[ -S /var/run/docker.sock ]] && daemon_works /var/run/docker.sock; then
    log "using system Docker daemon at /var/run/docker.sock"
    exit 0
fi

log "starting rootless Docker daemon at $SOCK"
mkdir -p "$RUNDIR" "$RUNDIR/docker" "$RUNDIR/rootlesskit" \
         "$HOME/.local/share/docker" "$HOME/.config/docker" "$HOME/.local/state/docker"

nohup rootlesskit \
    --net=slirp4netns \
    --copy-up=/etc --copy-up=/run \
    --disable-host-loopback \
    --state-dir="$RUNDIR/rootlesskit" \
    dockerd \
        --host="unix://$SOCK" \
        --data-root="$HOME/.local/share/docker" \
        --exec-root="$RUNDIR/docker" \
        --pidfile="$RUNDIR/docker.pid" \
        --iptables=false --ip6tables=false --bridge=none \
        --storage-driver=vfs \
    >"$LOG" 2>&1 &
echo $! >"$PIDFILE"

for _ in $(seq 1 60); do
    if daemon_works "$SOCK"; then
        log "daemon ready (server $(docker -H "unix://$SOCK" info --format '{{.ServerVersion}}'))"
        exit 0
    fi
    sleep 0.5
done

log "daemon failed to start; last 30 lines of $LOG:"
tail -30 "$LOG" >&2
exit 1
