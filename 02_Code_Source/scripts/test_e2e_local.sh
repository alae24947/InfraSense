#!/usr/bin/env bash
# End-to-end on the local Docker broker (passwords + ACL): Edge emulator (edge21) -> Mosquitto -> Fog service (fog21)
# -> fog/state, captured by a read-only viewer (viewer21) and checked with IT-1. Needs: docker compose up -d mosquitto.
# Usage: bash 02_Code_Source/scripts/test_e2e_local.sh [OUT_DIR]   Exit 0 = all PASS.
set -uo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; ROOT="$(cd "$SRC/.." && pwd)"
OUT="${1:-$ROOT/03_Simulation/mqtt_logs/$(date +%F)_e2e_local}"; mkdir -p "$OUT"
PY="${PYTHON:-$ROOT/.venv/Scripts/python}"; [ -x "$PY" ] || PY="$ROOT/.venv/bin/python"
set -a; . "$SRC/.env"; set +a
C=infrasense21-mosquitto
DB="$OUT/fog.sqlite"; rm -f "$DB"
# clear retained fog/state + status from earlier runs (as fog21 / edge21, the only writers)
MSYS_NO_PATHCONV=1 docker exec $C mosquitto_pub -u "$FOG_USER" -P "$FOG_PASSWORD" -r -n -t m2i2a/equipe21/building1/fog/state
MSYS_NO_PATHCONV=1 docker exec $C mosquitto_pub -u "$EDGE_USER" -P "$EDGE_PASSWORD" -r -n -t m2i2a/equipe21/building1/status
MSYS_NO_PATHCONV=1 docker exec $C sh -c "mosquitto_sub -u '$VIEWER_USER' -P '$VIEWER_PASSWORD' -t 'm2i2a/equipe21/#' -v -W 30 > /tmp/viewer.log 2>&1" &
V=$!
"$PY" "$SRC/fog/service/fog_service.py" --host localhost --port 1883 --local --max-seconds 25 --db "$DB" > "$OUT/fog_service.log" 2>&1 &
FOGP=$!
sleep 3
"$PY" "$SRC/scripts/edge_emulator.py" --host localhost --local -n 60 --interval 0.25 --d-ramp 0:0.12 --shock-at 10 > "$OUT/edge_emulator.log" 2>&1
wait $FOGP; wait $V
MSYS_NO_PATHCONV=1 docker exec $C cat /tmp/viewer.log > "$OUT/sub_viewer.log"
r() { if eval "$2"; then echo "PASS $1"; else echo "FAIL $1"; fi; }
{
echo "E2E local $(date -u +%FT%TZ)"
r "emulator: 60 telemetry sent, QoS 1 alert acknowledged" "[ \$(grep -c '^\[TEL\]' '$OUT/edge_emulator.log') = 60 ] && grep -q 'ALERT q1\] seq=0 ok=1' '$OUT/edge_emulator.log'"
r "fog: reached Surveillance then Danger" "grep -q 'state=1 (Surveillance) CHANGED' '$OUT/fog_service.log' && grep -q 'state=2 (Danger) CHANGED' '$OUT/fog_service.log'"
r "fog: shock alert received" "grep -q '/alert ' '$OUT/fog_service.log'"
r "viewer: fog/state published through the ACL" "grep -q 'building1/fog/state ' '$OUT/sub_viewer.log'"
r "viewer: status online + offline" "grep -q '\"online\"' '$OUT/sub_viewer.log' && grep -q '\"offline\"' '$OUT/sub_viewer.log'"
r "sqlite: telemetry, alert and decisions stored" "\"$PY\" -c \"import sqlite3,sys;d=sqlite3.connect(sys.argv[1]);t,a,f=[d.execute(f'select count(*) from {x}').fetchone()[0] for x in ('telemetry','alert','fog_state')];print('  rows: telemetry',t,'alert',a,'fog_state',f);sys.exit(0 if t>=55 and a==1 and f>=50 else 1)\" '$DB'"
"$PY" "$SRC/scripts/validate_contract.py" --log "$OUT/sub_viewer.log" --strict | tail -1
r "IT-1 on everything the viewer saw: 0 rejected" "[ \${PIPESTATUS[0]:-0} = 0 ] && \"$PY\" '$SRC/scripts/validate_contract.py' --log '$OUT/sub_viewer.log' --strict >/dev/null"
} | tee "$OUT/tests.txt"
P=$(grep -c '^PASS' "$OUT/tests.txt"); F=$(grep -c '^FAIL' "$OUT/tests.txt")
echo "E2E SUMMARY: $P PASS, $F FAIL" | tee -a "$OUT/tests.txt"
[ "$F" = 0 ]
