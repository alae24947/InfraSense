#!/usr/bin/env bash
# All automatic checks of the repo (README Step 0 + the Edge/Fog/Cloud checks). Logs in 03_Simulation/checks/.
# Usage (repo root, Git Bash/WSL/Linux):  bash 02_Code_Source/scripts/run_all_checks.sh [--broker] [--docker [--restart]]
#   --broker   also IT-6 (ACL) + end-to-end on the local Docker broker (needs: docker compose up -d mosquitto)
#   --docker   D10: build + start the whole stack (mosquitto, cloud, fog, dashboard), wait until healthy, IT-6 ACL,
#              TLS 8883 refuses clients without the right certificate / credentials, API key refusal on the container,
#              E2E emulator -> Fog -> Cloud (+ Cloud holds the Fog's data, D6), save `docker compose logs`
#              in 03_Simulation/mqtt_logs/$J3_LOG_DIR (default j3_docker_latest). Needs Docker running + .env + certs.
#   --restart  with --docker: D6 test, Cloud stopped 2 min while the emulator streams, nothing lost.
# Needs: Python venv with 02_Code_Source/requirements.txt (+ paho-mqtt, numpy for --docker); g++ or Docker (gcc:14 image) for the C++ checks.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"; S="$ROOT/02_Code_Source/scripts"; OUT="$ROOT/03_Simulation/checks"
mkdir -p "$OUT"
BROKER=0; DOCKER=0; RESTART=0
for a in "$@"; do case "$a" in --broker) BROKER=1 ;; --docker) DOCKER=1 ;; --restart) RESTART=1 ;; *) echo "unknown option: $a"; exit 2 ;; esac; done
export PYTHON="${PYTHON:-}"; if [ -z "$PYTHON" ]; then for c in "$ROOT/.venv/Scripts/python" "$ROOT/.venv/bin/python" "$ROOT/02_Code_Source/.venv/bin/python" python3 python; do
  if command -v "$c" >/dev/null 2>&1 || [ -x "$c" ]; then PYTHON="$c"; break; fi; done; fi
declare -a R
step() {   # name, log, command...
  local name="$1" log="$2"; shift 2
  echo "=== $name"
  if "$@" > "$OUT/$log" 2>&1; then R+=("PASS $name"); else R+=("FAIL $name (see 03_Simulation/checks/$log)"); fi
  tail -2 "$OUT/$log"
}
step "data tests (21)"                 data_tests.log    "$PYTHON" "$ROOT/02_Code_Source/ia/tests/run_data_tests.py"
step "IT-1 contract self-test"         it1_selftest.log  "$PYTHON" "$S/validate_contract.py"
step "IT-8 desktop, clamp off"         it8_clamp0.log    bash "$S/run_it8_host.sh" 0
step "IT-8 desktop, clamp on (P5)"     it8_clamp1.log    bash "$S/run_it8_host.sh" 1
step "Edge logic host test + IT-1"     edge_logic.log    bash "$S/run_edge_logic_host.sh"
step "Fog engine unit test"            fog_engine.log    "$PYTHON" "$S/test_fog_engine.py"
step "Fog model pipeline (D3, D8)"    fog_model_pipeline.log "$PYTHON" "$S/test_fog_model_pipeline.py"
step "Fog engine with model (D4)"     fog_engine_model.log "$PYTHON" "$S/test_fog_engine_model.py"
step "Retraining criterion (D8)"      retrain_criterion.log "$PYTHON" "$S/test_retrain_criterion.py"
step "Edge model header (B2)"          model_edge.log    bash "$S/run_model_edge_host.sh"
step "Edge replay model vs test_data (D2)" replay_edge.log bash "$S/run_replay_edge_host.sh"
step "Edge replay PC = Wokwi capture (D2, F.6)" replay_parity.log "$PYTHON" "$S/check_replay_parity.py"
step "03_Simulation in sync with edge" wokwi_sync.log    bash "$S/sync_wokwi.sh" --check
step "Cloud API pytest (B4, D6, D7, D9)" cloud_api.log    "$PYTHON" -m pytest -q "$ROOT/02_Code_Source/cloud/api/tests"
step "API key refusal (D10)"           api_refus.log     "$PYTHON" "$S/test_api_refus.py" --inprocess
step "Fog outbox store-and-forward (D6)" cloud_outbox.log "$PYTHON" "$S/test_cloud_outbox.py"
step "Fog -> Cloud chain + model update (D6, D9)" fog_cloud_chain.log "$PYTHON" "$S/test_fog_cloud_chain.py"
if [ "$BROKER" = 1 ]; then
  step "IT-6 broker auth + ACL"        it6_acl.log       bash "$S/test_broker_acl.sh"
  step "E2E Edge->broker->Fog (local)" e2e_local.log     bash "$S/test_e2e_local.sh"
fi
if [ "$DOCKER" = 1 ]; then   # D10
  J3DIR="$ROOT/03_Simulation/mqtt_logs/${J3_LOG_DIR:-j3_docker_latest}"; mkdir -p "$J3DIR"
  SINCE=$(date -u +%Y-%m-%dT%H:%M:%SZ)      # save the containers' logs of THIS run only (whole history = MBs, ZIP < 20 MB)
  step "D10 Docker stack up and healthy"       docker_up.log     bash "$S/docker_up_wait.sh"
  [ "$BROKER" = 1 ] || step "IT-6 broker auth + ACL" it6_acl.log bash "$S/test_broker_acl.sh"
  step "D10 TLS 8883 refuses no-cert/bad creds" tls_refusal.log   "$PYTHON" "$S/test_tls_refusal.py"
  step "D10 API key refusal on the container"  api_refus_docker.log "$PYTHON" "$S/test_api_refus.py" --url http://localhost:8000
  step "D10 E2E emulator->Fog->Cloud (Docker)" e2e_docker.log    bash "$S/test_e2e_docker.sh"
  step "D6 Cloud container holds the Fog data" cloud_data.log    "$PYTHON" "$S/check_cloud_data.py"
  if [ "$RESTART" = 1 ]; then
    step "D6 Cloud stopped 2 min, nothing lost" cloud_restart.log bash "$S/test_cloud_restart.sh" "$J3DIR/d6_cloud_restart"
  fi
  ( cd "$ROOT/02_Code_Source" && docker compose ps > "$J3DIR/docker_compose_ps.txt" 2>&1
    docker compose logs --no-color --timestamps --since "$SINCE" > "$J3DIR/docker_compose.log" 2>&1 ) \
    && echo "docker compose logs saved: $J3DIR/docker_compose.log"
  for f in docker_up tls_refusal api_refus_docker e2e_docker cloud_data it6_acl cloud_restart; do
    [ -f "$OUT/$f.log" ] && cp "$OUT/$f.log" "$J3DIR/"; done
fi
echo; printf '%s\n' "${R[@]}" | tee "$OUT/summary.txt"
F=$(printf '%s\n' "${R[@]}" | grep -c '^FAIL'); echo "ALL CHECKS: $(( ${#R[@]} - F )) PASS, $F FAIL ($(date -u +%FT%TZ))" | tee -a "$OUT/summary.txt"
[ "$F" = 0 ]
