#!/usr/bin/env bash
# D10: emulator -> Mosquitto -> Fog (Docker) -> Cloud API, against the running stack. Needs: docker compose up, .env, venv with paho-mqtt + numpy.
set -uo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; cd "$SRC"
set -a; . ./.env; set +a
PY="${PYTHON:-}"; [ -n "$PY" ] || { for c in "$SRC/.venv/bin/python" "$SRC/../.venv/bin/python" python3; do command -v "$c" >/dev/null 2>&1 || [ -x "$c" ] && { PY="$c"; break; }; done; }
fail=0
START=$(date +%s%3N)
echo "-- emulator: 30 telemetry, damage ramp 0 -> 0.12, shocks at 10 and 22"
"$PY" scripts/edge_emulator.py --local --host localhost --port 1883 --bldg building1 -n 30 --interval 0.3 --d-ramp 0:0.12 --shock-at 10,22 || { echo "FAIL: emulator"; exit 1; }
sleep 3
echo "-- Fog decision (retained fog/state) newer than the start of this run"
MSG=$(docker compose exec -T mosquitto mosquitto_sub -h localhost -p 1883 -u "$VIEWER_USER" -P "$VIEWER_PASSWORD" -t "m2i2a/equipe21/building1/fog/state" -C 1 -W 10) || MSG=""
echo "$MSG"
if [ -n "$MSG" ] && "$PY" -c "import json,sys; d=json.loads(sys.argv[1]); sys.exit(0 if d['ts_ms']>=int(sys.argv[2]) and d['state'] in (0,1,2) else 1)" "$MSG" "$START"; then echo "PASS fog/state published during this run"; else echo "FAIL no fog/state newer than the run start"; fail=1; fi
echo "-- Cloud API answers with the API key"
code=$(curl -s -o /tmp/etat.json -w '%{http_code}' -H "X-API-Key: ${CLOUD_API_KEY:-}" "http://localhost:8000/api/etat?bldg=building1")
[ "$code" = 200 ] && echo "PASS /api/etat -> 200: $(head -c 200 /tmp/etat.json)" || { echo "FAIL /api/etat -> $code"; fail=1; }
echo "-- Dashboard health"
h=$(curl -s http://localhost:8501/_stcore/health); [ "$h" = ok ] && echo "PASS dashboard health ok" || { echo "FAIL dashboard health: '$h'"; fail=1; }
exit $fail
