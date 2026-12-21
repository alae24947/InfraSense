#!/usr/bin/env bash
# D2: replay test_data.h through the Edge model on host (no Wokwi needed). Exit 0 = all PASS.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT="$ROOT/03_Simulation/checks"; mkdir -p "$OUT"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT          # local binary: an existing, private temp folder
BIN="$TMP/replay_edge_host"
CXX="${CXX:-g++}"
if ! command -v "$CXX" >/dev/null 2>&1; then
  if command -v docker >/dev/null 2>&1; then
    # Git Bash: Windows host path for the volume, and no MSYS rewriting of /w and /tmp (same as run_model_edge_host.sh).
    # Compile and run in ONE container: a binary written in a --rm container's /tmp is gone with that container.
    H="$ROOT"; command -v cygpath >/dev/null 2>&1 && H="$(cygpath -w "$ROOT")"
    MSYS_NO_PATHCONV=1 docker run --rm -v "$H:/w" -w /w gcc:14 sh -c \
      "g++ -std=c++17 -Wall -Wextra -Werror -O2 -I02_Code_Source/edge 02_Code_Source/scripts/replay_edge_host.cpp -o /tmp/r && /tmp/r" \
      | tee "$OUT/replay_edge.log"; exit ${PIPESTATUS[0]}
  fi
  echo "g++ not found" >&2; exit 2
fi
"$CXX" -std=c++17 -Wall -Wextra -Werror -O2 -I"$ROOT/02_Code_Source/edge" "$ROOT/02_Code_Source/scripts/replay_edge_host.cpp" -o "$BIN"
"$BIN" | tee "$OUT/replay_edge.log"
