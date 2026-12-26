# shellcheck shell=bash
# Read by both scripts. The tests set other names, so they never touch the stack in use.
export MONITORING=${MONITORING:-bms-monitoring}
export TARGETS=${TARGETS:-$PWD/targets}
export PROMETHEUS_PORT=${PROMETHEUS_PORT-9090} LOKI_PORT=${LOKI_PORT-3100}

# Lets Prometheus reach one sandbox. Without monitoring there is nothing to do.
connect_prometheus() {
  local network=bms-sbx-$1 prometheus=$MONITORING-prometheus
  docker inspect "$prometheus" >/dev/null 2>&1 || return 0
  docker network connect "$network" "$prometheus" 2>/dev/null ||
    docker network inspect --format '{{range .Containers}}{{println .Name}}{{end}}' "$network" 2>/dev/null |
      grep --quiet --line-regexp "$prometheus" ||
    echo "Prometheus could not join sandbox $1, so it has no metrics." >&2
}

disconnect_prometheus() {
  docker network disconnect --force "bms-sbx-$1" "$MONITORING-prometheus" >/dev/null 2>&1 || true
}
