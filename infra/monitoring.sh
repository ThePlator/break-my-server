#!/usr/bin/env bash
# Starts and stops the metrics and logs on this machine.
#
#   infra/monitoring.sh start                        Prometheus opens at http://127.0.0.1:9090
#   infra/monitoring.sh logs <id> <service> [text]   the last 10 minutes of web, api or db
#   infra/monitoring.sh stop                         also deletes the saved metrics and logs
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
source infra/monitoring-lib.sh

usage() {
  sed -n '4,6s/^# *//p' infra/monitoring.sh >&2
  exit 2
}

compose() { docker compose --project-name "$MONITORING" --file infra/compose.monitoring.yml "$@"; }

start() {
  mkdir -p "$TARGETS"
  compose up --detach --wait --wait-timeout 90
  # Sandboxes started from now on connect themselves.
  local file
  for file in "$TARGETS"/*.json; do
    [[ -e $file ]] && connect_prometheus "$(basename "$file" .json)"
  done
  local ready
  for ((ready = 0; ready < 60; ready++)); do
    if curl --silent --fail --output /dev/null "$(loki)/ready"; then
      echo "Prometheus: http://$(docker port "$MONITORING-prometheus" 9090)"
      echo "Loki: $(loki)"
      return
    fi
    sleep 1
  done
  echo "Loki did not start. See: docker logs $MONITORING-loki" >&2
  exit 1
}

loki() { echo "http://$(docker port "$MONITORING-loki" 3100)"; }

logs() {
  local id=${1:-} service=${2:-} text=${3:-}
  [[ $id =~ ^[a-z2-7]{6}$ && $service =~ ^(web|api|db)$ ]] || usage
  local query="{sandbox=\"$id\", service=\"$service\"}"
  [[ -z $text ]] || query+=" |= $(jq --null-input --arg text "$text" '$text')"
  curl --silent --show-error --fail-with-body --get "$(loki)/loki/api/v1/query_range" \
    --data-urlencode "query=$query" --data-urlencode since=10m --data-urlencode limit=100 |
    jq --raw-output '[.data.result[].values[]] | sort_by(.[0] | tonumber) | .[][1] | rtrimstr("\n")'
}

stop() { compose down --volumes --timeout 5; }

command=${1:-}
shift || true
case $command in
  start | logs | stop) "$command" "$@" ;;
  *) usage ;;
esac
