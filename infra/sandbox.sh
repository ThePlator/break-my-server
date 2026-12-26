#!/usr/bin/env bash
# Starts and wipes one sandbox on this machine.
#
#   infra/sandbox.sh start [id] [port]   with a port, the shop opens at http://127.0.0.1:<port>
#   infra/sandbox.sh wipe [id]
#   infra/sandbox.sh build               only builds the images
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

usage() {
  sed -n '4,6s/^# *//p' infra/sandbox.sh >&2
  exit 2
}

command=${1:-}
export SBX=${2:-devbox} SHOP_PORT=${3:-}
export REGISTRY=bms TAG=dev
[[ $SBX =~ ^[a-z2-7]{6}$ ]] || { echo "A sandbox ID is six characters from a-z and 2-7." >&2; exit 2; }
project=bms-sbx-$SBX
source infra/monitoring-lib.sh

build() {
  docker build --quiet --tag "$REGISTRY/shop-db:$TAG" shop/db
  docker build --quiet --tag "$REGISTRY/shop-web:$TAG" shop/web
  local version
  for version in v1 v2; do
    docker build --quiet --tag "$REGISTRY/shop-api:$version" \
      --file shop/api/Dockerfile --build-arg "SHOP_VERSION=$version" .
  done
}

password() { od -An -N16 -tx1 /dev/urandom | tr -d ' \n'; }

wipe() {
  rm -f "$TARGETS/$SBX.json"
  disconnect_prometheus "$SBX"
  # These sit on the sandbox network, which cannot be removed before them.
  docker rm --force "bms-injector-$SBX" "bms-checker-$SBX" >/dev/null 2>&1 || true
  docker compose --project-name "$project" down --volumes --timeout 2
  # Monitoring that was starting at this moment may have joined again and kept the network.
  if docker network inspect "$project" >/dev/null 2>&1; then
    disconnect_prometheus "$SBX"
    docker network rm "$project" >/dev/null
  fi
}

start() {
  # New passwords would not match those in an existing database.
  if [[ -n $(docker ps --all --quiet --filter "label=com.docker.compose.project=$project") ]]; then
    echo "Sandbox $SBX already exists. Wipe it first: infra/sandbox.sh wipe $SBX" >&2
    exit 1
  fi
  build >/dev/null

  POSTGRES_PASSWORD=$(password)
  SHOP_APP_PASSWORD=$(password)
  SHOP_OPS_PASSWORD=$(password)
  export POSTGRES_PASSWORD SHOP_APP_PASSWORD SHOP_OPS_PASSWORD

  # The name is given here too, because COMPOSE_PROJECT_NAME would replace the one in the file.
  local compose=(docker compose --project-name "$project" --file infra/compose.sandbox.yml)
  [[ -z $SHOP_PORT ]] || compose+=(--file infra/compose.dev.yml)
  # Naming the services leaves api-v2 created but not started.
  if ! { "${compose[@]}" create &&
    "${compose[@]}" up --no-recreate --wait --wait-timeout 90 db api-v1 web; }; then
    docker compose --project-name "$project" logs --tail 50 >&2 || true
    wipe
    echo "Sandbox $SBX did not start, so it was wiped. The reason is above." >&2
    exit 1
  fi
  mkdir -p "$TARGETS"
  # Prometheus must never read a half-written file, so it is moved into place.
  printf '[{"targets": ["api-%s:8000"], "labels": {"sandbox": "%s"}}]\n' "$SBX" "$SBX" \
    >"$TARGETS/$SBX.tmp"
  mv "$TARGETS/$SBX.tmp" "$TARGETS/$SBX.json"
  connect_prometheus "$SBX"
  echo "Sandbox $SBX is ready."
  [[ -z $SHOP_PORT ]] || echo "Shop: http://$(docker port "$project-web" 8080)"
}

case $command in
  start | wipe | build) "$command" ;;
  *) usage ;;
esac
