#!/usr/bin/env bash
# D6 "fini quand": Cloud stopped 2 minutes then restarted, NO message lost (Fog outbox, API dedup).
# Real chain in Docker: edge_emulator.py (edge21) -> Mosquitto -> Fog container (outbox) -> Cloud container (SQLite).
#   1. the emulator streams telemetry for ~4 min (+ 1 shock alert);
#   2. 20 s in, the cloud container is stopped for OUTAGE_S (default 120 s), then started again;
#   3. when the Fog outbox is empty: every message the Fog queued since the start (telemetry, alert, status, states)
#      must be in the Cloud database exactly once (Cloud row increase = Fog outbox rows of this run, per kind).
# Usage (from anywhere, stack up: docker compose up -d --build):
#   bash 02_Code_Source/scripts/test_cloud_restart.sh [OUT_DIR] [OUTAGE_S]     Exit 0 = all PASS.
set -uo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; ROOT="$(cd "$SRC/.." && pwd)"
OUT="${1:-$ROOT/03_Simulation/mqtt_logs/d6_cloud_restart_latest}"; OUTAGE_S="${2:-120}"; mkdir -p "$OUT"
PY="${PYTHON:-$ROOT/.venv/Scripts/python}"; [ -x "$PY" ] || PY="$ROOT/.venv/bin/python"; [ -x "$PY" ] || PY=python
cd "$SRC"
set -a; . ./.env; set +a
URL=http://localhost:8000
api() { curl -sf -H "X-API-Key: $CLOUD_API_KEY" "$URL$1"; }
wait_health() { for _ in $(seq 1 60); do curl -sf "$URL/health" >/dev/null && return 0; sleep 1; done; return 1; }
fog_sql() { MSYS_NO_PATHCONV=1 docker compose exec -T fog python -c "import sqlite3,sys; print(sqlite3.connect('/data/fog.sqlite').execute(sys.argv[1]).fetchone()[0])" "$1" | tr -d '\r'; }
log() { echo "[$(date -u +%T)] $*" | tee -a "$OUT/run.log"; }
: > "$OUT/run.log"

docker compose up -d mosquitto cloud fog >/dev/null 2>&1
wait_health || { log "cloud not healthy"; exit 1; }
sleep 3
T0=$(($(date +%s) * 1000)); SINCE=$(date -u +%Y-%m-%dT%H:%M:%SZ)   # container logs of this test only
BEFORE=$(api /api/compteurs); log "Cloud before: $BEFORE"

N=240
log "emulator: $N telemetry, 1 per second, shock at #30"
"$PY" "$SRC/scripts/edge_emulator.py" --host localhost --local -n $N --interval 1.0 --d-ramp 0:0.12 --shock-at 30 \
  > "$OUT/edge_emulator.log" 2>&1 &
EMU=$!
sleep 20
log "STOP cloud for $OUTAGE_S s"; docker compose stop cloud >/dev/null 2>&1
sleep "$OUTAGE_S"
WAITING=$(fog_sql "select count(*) from outbox where sent = 0"); log "Fog outbox waiting during the outage: $WAITING"
log "START cloud"; docker compose start cloud >/dev/null 2>&1
wait_health || { log "cloud did not come back"; exit 1; }
wait $EMU
for _ in $(seq 1 90); do [ "$(fog_sql 'select count(*) from outbox where sent = 0')" = 0 ] && break; sleep 2; done
AFTER=$(api /api/compteurs); log "Cloud after:  $AFTER"
for k in telemetry alert state status; do eval "FOG_$k=$(fog_sql "select count(*) from outbox where kind = '$k' and created_ms >= $T0")"; done
LEFT=$(fog_sql "select count(*) from outbox where sent = 0")
d() { "$PY" -c "import json,sys; print(json.loads(sys.argv[2])[sys.argv[1]] - json.loads(sys.argv[3])[sys.argv[1]])" "$1" "$AFTER" "$BEFORE"; }
r() { if eval "$2"; then echo "PASS $1"; else echo "FAIL $1"; fi; }
{
echo "D6 Cloud restart test $(date -u +%FT%TZ), outage ${OUTAGE_S} s"
r "messages waited in the Fog outbox while the Cloud was down ($WAITING)" "[ '$WAITING' -gt 0 ]"
r "Fog outbox empty after the restart ($LEFT left)" "[ '$LEFT' = 0 ]"
r "telemetry: Cloud +$(d mesures) = Fog queued $FOG_telemetry" "[ '$(d mesures)' = '$FOG_telemetry' ] && [ '$FOG_telemetry' -ge $((N - 2)) ]"
r "alerts: Cloud +$(d alertes) = Fog queued $FOG_alert" "[ '$(d alertes)' = '$FOG_alert' ] && [ '$FOG_alert' -ge 1 ]"
r "Fog decisions: Cloud +$(d etats) = Fog queued $FOG_state" "[ '$(d etats)' = '$FOG_state' ] && [ '$FOG_state' -gt 0 ]"
r "status: Cloud +$(d statuts) = Fog queued $FOG_status" "[ '$(d statuts)' = '$FOG_status' ]"
} | tee "$OUT/tests.txt"
docker compose logs --no-color --since "$SINCE" fog > "$OUT/fog.log" 2>&1
docker compose logs --no-color --since "$SINCE" cloud > "$OUT/cloud.log" 2>&1
grep -E "\[CLOUD\]" "$OUT/fog.log" | head -20 >> "$OUT/run.log"
P=$(grep -c '^PASS' "$OUT/tests.txt"); F=$(grep -c '^FAIL' "$OUT/tests.txt")
echo "D6 SUMMARY: $P PASS, $F FAIL (logs in $OUT)" | tee -a "$OUT/tests.txt"
[ "$F" = 0 ]
