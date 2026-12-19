#!/usr/bin/env bash
# Copies the Edge firmware into 03_Simulation/ (the files you paste/upload into the public wokwi.com project).
# Source of truth = 02_Code_Source/edge/. Usage: bash 02_Code_Source/scripts/sync_wokwi.sh [--check]
# --check: exit 1 if 03_Simulation/ differs from edge/ (run before committing).
set -euo pipefail
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; SIM="$(cd "$SRC/../03_Simulation" && pwd)"
E="$SRC/edge"
<<<<<<< HEAD
pairs=("firmware.ino:sketch.ino" "config.h:config.h" "features_edge.h:features_edge.h" "edge_logic.h:edge_logic.h" "diagram.json:diagram.json")
=======
pairs=("firmware.ino:sketch.ino" "config.h:config.h" "features_edge.h:features_edge.h" "edge_logic.h:edge_logic.h" "model_edge.h:model_edge.h" "test_data.h:test_data.h" "diagram.json:diagram.json")
>>>>>>> origin/main
rc=0
for p in "${pairs[@]}"; do
  s="${p%%:*}"; d="${p##*:}"
  if [ "${1:-}" = --check ]; then cmp -s "$E/$s" "$SIM/$d" || { echo "DIFF edge/$s vs 03_Simulation/$d"; rc=1; }
  else cp "$E/$s" "$SIM/$d"; echo "copied edge/$s -> 03_Simulation/$d"; fi
done
[ "${1:-}" = --check ] || printf 'MQTT\nDHT sensor library for ESPx\n' > "$SIM/libraries.txt"
[ "${1:-}" = --check ] && [ $rc = 0 ] && echo "03_Simulation in sync with edge/"
exit $rc
