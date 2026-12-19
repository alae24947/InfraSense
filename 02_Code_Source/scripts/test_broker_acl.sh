#!/usr/bin/env bash
# IT-6: broker authentication + ACL refusals (README Step 1b, CdC E5). Needs: docker compose up -d mosquitto, .env.
# Usage: bash 02_Code_Source/scripts/test_broker_acl.sh [OUT_DIR]   (default 03_Simulation/mqtt_logs/<date>_acl)
# Exit 0 = all 6 tests pass. Saves broker.log, sub_local.log, tests.txt as evidence.
set -uo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; ROOT="$(cd "$SRC/.." && pwd)"
OUT="${1:-$ROOT/03_Simulation/mqtt_logs/$(date +%F)_acl}"; mkdir -p "$OUT"
set -a; . "$SRC/.env"; set +a
C=infrasense21-mosquitto; T=m2i2a/equipe21/building1
PY="${PYTHON:-$ROOT/.venv/Scripts/python}"; [ -x "$PY" ] || PY="$ROOT/.venv/bin/python"; [ -x "$PY" ] || PY=python3
dx() { MSYS_NO_PATHCONV=1 docker exec "$@"; }
SINCE="$(date -u +%FT%TZ)"
dx $C sh -c "mosquitto_sub -u '$FOG_USER' -P '$FOG_PASSWORD' -t 'm2i2a/equipe21/#' -v -W 12 > /tmp/sub.log 2>&1" &
SUB=$!; sleep 2
res() { if [ "$1" = ok ]; then echo "PASS $2"; else echo "FAIL $2"; fi; }
{
echo "IT-6 broker ACL tests $(date -u +%FT%TZ) (passwords from .env, not shown)"
o=$(dx $C mosquitto_pub -t $T/telemetry -m x 2>&1); echo "1 anonymous -> $o"
echo "$o" | grep -qiE 'not authori|refused' && res ok "1 anonymous refused" || res ko "1 anonymous refused"
o=$(dx $C mosquitto_pub -u "$EDGE_USER" -P wrong -t $T/telemetry -m x 2>&1); echo "2 wrong password -> $o"
echo "$o" | grep -qiE 'not authori|refused|bad user' && res ok "2 wrong password refused" || res ko "2 wrong password refused"
dx $C mosquitto_pub -u "$EDGE_USER" -P "$EDGE_PASSWORD" -t $T/fog/state -m hack-fogstate; echo "3 edge writes fog/state (should be dropped)"
dx $C mosquitto_pub -u "$EDGE_USER" -P "$EDGE_PASSWORD" -t $T/cmd/model -m hack-cmd; echo "4 edge forges cmd/model (should be dropped)"
dx -i $C mosquitto_pub -u "$EDGE_USER" -P "$EDGE_PASSWORD" -q 1 -t $T/alert -s < "$SRC/contract/examples/alert.json"; echo "5 edge alert QoS 1 (allowed), rc=$?"
o=$(dx $C mosquitto_sub -u "$VIEWER_USER" -P "$VIEWER_PASSWORD" -t $T/cmd/model -C 1 -W 2 2>&1; dx $C mosquitto_pub -u "$VIEWER_USER" -P "$VIEWER_PASSWORD" -t $T/cmd/model -m hack-viewer 2>&1); echo "6 viewer publishes cmd/model (should be dropped)"
} | tee "$OUT/tests.txt"
wait $SUB
dx $C cat /tmp/sub.log > "$OUT/sub_local.log"
docker logs --since "$SINCE" $C > "$OUT/broker.log" 2>&1
{
grep -q hack "$OUT/sub_local.log" && res ko "3,4,6 forged messages never delivered" || res ok "3,4,6 forged messages never delivered"
n=$(grep -c 'Denied PUBLISH' "$OUT/broker.log"); [ "$n" -ge 3 ] && res ok "3,4,6 broker logged $n 'Denied PUBLISH'" || res ko "3,4,6 broker logged $n 'Denied PUBLISH' (want >= 3)"
grep -q "$T/alert" "$OUT/sub_local.log" && res ok "5 alert delivered to fog21" || res ko "5 alert delivered to fog21"
"$PY" "$SRC/scripts/validate_contract.py" --log "$OUT/sub_local.log" --strict | tail -1
[ "${PIPESTATUS[0]}" = 0 ] && res ok "5 IT-1 on sub_local.log: 0 rejected" || res ko "5 IT-1 on sub_local.log"
} | tee -a "$OUT/tests.txt"
P=$(grep -c '^PASS' "$OUT/tests.txt"); F=$(grep -c '^FAIL' "$OUT/tests.txt")
echo "IT-6 SUMMARY: $P PASS, $F FAIL" | tee -a "$OUT/tests.txt"
[ "$F" = 0 ] && [ "$P" = 6 ]
