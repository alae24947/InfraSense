#!/usr/bin/env bash
# D6 test: stop cloud-api ~2 min, restart it, check no message lost.
set -e
cd "$(dirname "$0")/.."          # now in 02_Code_Source (where docker-compose.yml lives)

API_KEY=$(grep -E '^CLOUD_API_KEY=' .env | cut -d= -f2)
URL=http://localhost:8000

wait_health() {
  for _ in $(seq 1 30); do
    curl -sf "$URL/health" >/dev/null && return 0
    sleep 1
  done
  echo "cloud-api did not become healthy" >&2
  exit 1
}

MEAS='{"schema":1,"node":"node1","bldg":"building1","seq":42,"ts_ms":1796457600000,"fw":"edge-0.1.0","rms_g":0.00424,"peak_g":0.006109,"crest":1.44,"f_hz":6.84,"t_c":20.0,"rh":55.0,"crack_mm":0.42,"flags":32,"n_win":4,"overflow":0}'
ALERT='{"schema":1,"node":"node1","bldg":"building1","seq":3,"ts_ms":1796457612340,"type":"shock","value":0.152,"threshold":0.05,"latency_us":850,"flags":48}'

# 0) make sure the stack is up
docker compose up -d cloud-api
wait_health

# 1) post a mesure and an alerte (with key)
echo "mesure first: $(curl -s -X POST -H "X-API-Key: $API_KEY" -H 'Content-Type: application/json' -d "$MEAS" $URL/api/mesures)"
echo "mesure dup:   $(curl -s -X POST -H "X-API-Key: $API_KEY" -H 'Content-Type: application/json' -d "$MEAS" $URL/api/mesures)"
echo "alerte first: $(curl -s -X POST -H "X-API-Key: $API_KEY" -H 'Content-Type: application/json' -d "$ALERT" $URL/api/alertes)"
echo "alerte dup:   $(curl -s -X POST -H "X-API-Key: $API_KEY" -H 'Content-Type: application/json' -d "$ALERT" $URL/api/alertes)"

# 2) stop the cloud container, wait ~2 min (task says 2 minutes)
docker compose stop cloud-api
echo "cloud-api stopped; waiting 120 s"
sleep 120

# 3) restart it
docker compose up -d cloud-api
wait_health

# 4) check: no message lost (etat still shows the stored messages)
echo "etat after restart (should contain the messages):"
curl -s -H "X-API-Key: $API_KEY" "$URL/api/etat"
echo

# 5) dedup still enforced after restart
echo "mesure dup after restart: $(curl -s -X POST -H "X-API-Key: $API_KEY" -H 'Content-Type: application/json' -d "$MEAS" $URL/api/mesures)"

# log note: save this run in 03_Simulation, e.g.
#   03_Simulation/mqtt_logs/2026-12-15_b6/test_cloud_restart.log
