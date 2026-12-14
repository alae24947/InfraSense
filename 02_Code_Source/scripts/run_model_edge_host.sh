#!/usr/bin/env bash
# Host test of edge/model_edge.h (task B2): compiles scripts/model_edge_host.cpp with the same strict flags as
# the other Edge host tests, then runs it. Usage: bash 02_Code_Source/scripts/run_model_edge_host.sh
# Needs g++ (or Docker gcc:14). Exit 0 = all PASS. Prints to stdout (run_all_checks.sh saves model_edge.log).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; SRC="$(cd "$HERE/.." && pwd)"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
cp "$HERE/model_edge_host.cpp" "$SRC/edge/model_edge.h" "$TMP/"
FLAGS="-O2 -std=c++17 -Wall -Wextra -Werror"
if command -v g++ >/dev/null 2>&1; then
  echo "compiler: $(g++ --version | head -1)"
  g++ $FLAGS -I"$TMP" "$TMP/model_edge_host.cpp" -o "$TMP/t"
  "$TMP/t"
else
  H="$TMP"; command -v cygpath >/dev/null 2>&1 && H="$(cygpath -w "$TMP")"
  echo "compiler: docker gcc:14"
  MSYS_NO_PATHCONV=1 docker run --rm -v "$H:/w" -w /w gcc:14 sh -c "g++ $FLAGS -I/w model_edge_host.cpp -o t && ./t"
fi