#!/usr/bin/env bash
# D10: build + start the stack and wait until every service is healthy/running (and stays so: catches crash loops).
set -uo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; cd "$SRC"
[ -f .env ] || { echo "FAIL: no .env (run: bash scripts/make_env.sh && bash scripts/gen_certs.sh)"; exit 1; }
docker compose up -d --build || { echo "FAIL: docker compose up"; exit 1; }
state() {  # service -> healthy|running|<other>
  local id; id=$(docker compose ps -q "$1"); [ -n "$id" ] || { echo missing; return; }
  docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$id"
}
all_ok() { local s bad=0; for svc in mosquitto cloud fog dashboard; do s=$(state "$svc"); echo "  $svc: $s"; case "$s" in healthy|running) ;; *) bad=1 ;; esac; done; return $bad; }
for i in $(seq 1 40); do          # up to ~200 s
  echo "check $i"; if all_ok; then sleep 6; echo "recheck after 6 s (crash-loop guard)"; if all_ok; then docker compose ps; echo "OK: stack healthy"; exit 0; fi; fi
  sleep 5
done
docker compose ps; echo "FAIL: stack not healthy in time"; exit 1
