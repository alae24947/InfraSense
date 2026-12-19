#!/usr/bin/env bash
# Host test of the Edge logic (edge_logic.h + features_edge.h + config.h), then IT-1 on every generated message.
# Usage: bash 02_Code_Source/scripts/run_edge_logic_host.sh     (g++ or Docker gcc:14). Exit 0 = all PASS.
# Prints to stdout (run_all_checks.sh saves it as 03_Simulation/checks/edge_logic.log); writes checks/edge_messages.log.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; SRC="$(cd "$HERE/.." && pwd)"; ROOT="$(cd "$SRC/.." && pwd)"
OUT="$ROOT/03_Simulation/checks"; mkdir -p "$OUT"
PY="${PYTHON:-}"; if [ -z "$PY" ]; then for c in "$ROOT/.venv/Scripts/python" "$ROOT/.venv/bin/python" python3 python; do
  if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi; done; fi
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
cp "$HERE/edge_logic_host.cpp" "$SRC/edge/"*.h "$TMP/"; rm -f "$TMP/secrets.h"
FLAGS="-O2 -std=c++17 -Wall -Wextra -Werror -DMODE_PUBLIC=1"
if command -v g++ >/dev/null 2>&1; then
  g++ $FLAGS -I"$TMP" "$TMP/edge_logic_host.cpp" -o "$TMP/t" && (cd "$TMP" && ./t msgs.log)
else
  H="$TMP"; command -v cygpath >/dev/null 2>&1 && H="$(cygpath -w "$TMP")"
  MSYS_NO_PATHCONV=1 docker run --rm -v "$H:/w" -w /w gcc:14 sh -c "g++ $FLAGS -I/w edge_logic_host.cpp -o t && ./t msgs.log"
fi | cat
RC=${PIPESTATUS[0]}
cp "$TMP/msgs.log" "$OUT/edge_messages.log"
"$PY" "$SRC/scripts/validate_contract.py" --log "$OUT/edge_messages.log" --strict | cat
RC2=${PIPESTATUS[0]}
exit $(( RC || RC2 ))
