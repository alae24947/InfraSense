#!/usr/bin/env bash
# All automatic checks of the repo (README Step 0 + the Edge/Fog checks). Logs in 03_Simulation/checks/.
# Usage (repo root, Git Bash/WSL/Linux):  bash 02_Code_Source/scripts/run_all_checks.sh [--broker]
#   --broker  also IT-6 (ACL) + end-to-end on the local Docker broker (needs: docker compose up -d mosquitto)
# Needs: Python venv with 02_Code_Source/requirements.txt; g++ or Docker (gcc:14 image) for the C++ checks.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"; S="$ROOT/02_Code_Source/scripts"; OUT="$ROOT/03_Simulation/checks"
mkdir -p "$OUT"
export PYTHON="${PYTHON:-}"; if [ -z "$PYTHON" ]; then for c in "$ROOT/.venv/Scripts/python" "$ROOT/.venv/bin/python" python3 python; do
  if command -v "$c" >/dev/null 2>&1; then PYTHON="$c"; break; fi; done; fi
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
step "03_Simulation in sync with edge" wokwi_sync.log    bash "$S/sync_wokwi.sh" --check
if [ "${1:-}" = --broker ]; then
  step "IT-6 broker auth + ACL"        it6_acl.log       bash "$S/test_broker_acl.sh"
  step "E2E Edge->broker->Fog (local)" e2e_local.log     bash "$S/test_e2e_local.sh"
fi
echo; printf '%s\n' "${R[@]}" | tee "$OUT/summary.txt"
F=$(printf '%s\n' "${R[@]}" | grep -c '^FAIL'); echo "ALL CHECKS: $(( ${#R[@]} - F )) PASS, $F FAIL ($(date -u +%FT%TZ))" | tee -a "$OUT/summary.txt"
[ "$F" = 0 ]
