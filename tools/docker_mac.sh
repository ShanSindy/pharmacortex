#!/usr/bin/env bash
# Project-local Docker engine on macOS (Apple Silicon) via Colima/Lima, for verifying deploy/compose.yaml.
# Usage: tools/docker_mac.sh start|stop|status|env      (eval "$(tools/docker_mac.sh env)" to use docker/compose directly)
# Expects colima, limactl, docker and the compose plugin under .local/ (see docs/deployment.md, "macOS"). VM disk and Lima
# state live in .local/lima; Colima 0.10 still keeps its small config and socket links in ~/.colima.
# Only deploy/ is shared with the VM, read-only (Compose secrets and the init script; the build context goes over the Docker API).
# Port forwarding is restricted to host loopback and the VM's internal DNS (port 53) is never forwarded: Colima's defaults
# forward guest ports bound to 0.0.0.0 to the host's 0.0.0.0, and its dnsmasq on [::1]:53 appeared on a wildcard host socket.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export LIMA_HOME="$root/.local/lima" COLIMA_HOME="$root/.local/colima" DOCKER_CONFIG="$root/.local/docker"
export PATH="$root/.local/tools/bin:$root/.local/tools/lima/bin:$PATH"

write_override() {
  mkdir -p "$LIMA_HOME/_config"
  cat > "$LIMA_HOME/_config/override.yaml" <<'YAML'
# Written by tools/docker_mac.sh. Override rules take precedence over Colima's generated ones.
portForwards:
  - guestPort: 53
    proto: any
    ignore: true
  - guestIP: 0.0.0.0
    guestPortRange: [1, 65535]
    hostIP: 127.0.0.1
    proto: any
YAML
}

case "${1:-status}" in
  start)
    write_override
    # 10-minute boot timeout: on a slow network the VM's boot-time apt update can exceed it; `status` then shows when it is up.
    colima start --vm-type vz --arch aarch64 --cpu 4 --memory 6 --disk 40 --runtime docker --mount "$root/deploy:r" "${@:2}"
    docker context use colima >/dev/null ;;
  stop) colima stop ;;
  status) colima status ;;
  env) printf 'export LIMA_HOME=%q COLIMA_HOME=%q DOCKER_CONFIG=%q PATH=%q\n' "$LIMA_HOME" "$COLIMA_HOME" "$DOCKER_CONFIG" "$PATH" ;;
  *) echo "usage: $0 start|stop|status|env" >&2; exit 2 ;;
esac
