#!/usr/bin/env bash
# IT-8 desktop half. Usage (repo root or anywhere):  bash 02_Code_Source/scripts/run_it8_host.sh [CLAMP 0|1] [float|double]
# Compiles edge/features_edge.h with g++ (or Docker gcc:14 if g++ is missing), runs the 45 vectors,
# then checks EACH vector file separately (README P4: clean_sine_6.84Hz exists in both files).
# test_vectors_telemetry.json (contract v3): 4-window telemetries, f_hz from the averaged spectrum.
# Prints to stdout (run_all_checks.sh saves it as 03_Simulation/checks/it8_clamp<0|1>.log); temp files only. Exit 0 = 0 FAIL.
set -euo pipefail
CLAMP="${1:-0}"; PREC="${2:-float}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$(cd "$HERE/.." && pwd)"; ROOT="$(cd "$SRC/.." && pwd)"
PRE="$SRC/ia/data_preprocessing"
PY="${PYTHON:-}"; if [ -z "$PY" ]; then for c in "$ROOT/.venv/Scripts/python" "$ROOT/.venv/bin/python" python3 python; do
  if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi; done; fi
case "$PY" in */*) PY="$(cd "$(dirname "$PY")" && pwd)/$(basename "$PY")";; esac   # absolute (the script cd's)
DBL=0; [ "$PREC" = double ] && DBL=1
FLAGS="-O2 -std=c++17 -Wall -Wextra -DFEAT_CLAMP_DELTA=$CLAMP -DFEAT_USE_DOUBLE=$DBL"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
cp "$HERE/it8_host.cpp" "$SRC/edge/features_edge.h" "$TMP/"
if command -v g++ >/dev/null 2>&1; then
  g++ $FLAGS -I"$TMP" "$TMP/it8_host.cpp" -o "$TMP/it8_host"; RUN=("$TMP/it8_host"); CXX="$(g++ --version | head -1)"
else
  HOSTTMP="$TMP"; command -v cygpath >/dev/null 2>&1 && HOSTTMP="$(cygpath -w "$TMP")"   # Git Bash -> Windows path for Docker
  MSYS_NO_PATHCONV=1 docker run --rm -v "$HOSTTMP:/w" -w /w gcc:14 g++ $FLAGS -I/w it8_host.cpp -o it8_host
  RUN=(env MSYS_NO_PATHCONV=1 docker run --rm -i -v "$HOSTTMP:/w" -w /w gcc:14 ./it8_host); CXX="docker gcc:14"
fi
TAG="clamp${CLAMP}_${PREC}"; LOG="$TMP/it8_host_${TAG}.log"; : > "$LOG"
echo "IT-8 desktop: $(date -u +%FT%TZ) compiler=$CXX $FLAGS" | tee -a "$LOG"
RC=0
for VF in test_vectors.json test_vectors_extra.json test_vectors_telemetry.json; do   # telemetry = contract v3 average
  "$PY" -c "import json,sys
for v in json.load(open(sys.argv[1],encoding='utf-8'))['vectors']:
    print(v['name'], len(v['window']), *v['window'])" "$PRE/$VF" > "$TMP/in.txt"
  "${RUN[@]}" < "$TMP/in.txt" > "$TMP/cpp_${VF%.json}_${TAG}.json" 2>>"$LOG"
  ( cd "$PRE" && "$PY" check_vectors.py "$VF" --results "$TMP/cpp_${VF%.json}_${TAG}.json" ) | tee -a "$LOG" || RC=1
done
echo "IT-8 desktop ($TAG): $([ $RC = 0 ] && echo 'PASS (0 FAIL)' || echo FAIL)" | tee -a "$LOG"
exit $RC
