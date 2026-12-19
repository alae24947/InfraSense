#!/usr/bin/env bash
# D2: replay test_data.h through the Edge model on host (no Wokwi needed). Exit 0 = all PASS.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT="$ROOT/03_Simulation/checks"; mkdir -p "$OUT"
BIN="/tmp/opencode/replay_edge_host"
CXX="${CXX:-g++}"
if ! command -v "$CXX" >/dev/null 2>&1; then
  if command -v docker >/dev/null 2>&1; then
    docker run --rm -v "$ROOT":/w -w /w gcc:14 g++ -std=c++17 -Wall -Wextra -Werror -O2 -I02_Code_Source/edge 02_Code_Source/scripts/replay_edge_host.cpp -o /tmp/replay_edge_host
    docker run --rm -v "$ROOT":/w -w /w gcc:14 /tmp/replay_edge_host | tee "$OUT/replay_edge.log"; exit ${PIPESTATUS[0]}
  fi
  echo "g++ not found" >&2; exit 2
fi
"$CXX" -std=c++17 -Wall -Wextra -Werror -O2 -I"$ROOT/02_Code_Source/edge" "$ROOT/02_Code_Source/scripts/replay_edge_host.cpp" -o "$BIN"
"$BIN" | tee "$OUT/replay_edge.log"
