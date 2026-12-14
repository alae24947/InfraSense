# ia/quantization

Task B2 (Jalon 3, Gantt 6.3): compression and export of the Edge shock model to C for the ESP32.

| File | Role |
|---|---|
| `export_edge_model.py` | Reads `ia/training/models/edge_shock_advanced_v2.joblib` (8 trees, depth 6), writes `edge/model_edge.h` and `export_edge_v2.md`, then compiles the header on the PC and checks that C and scikit-learn give the same predictions on validation |
| `export_edge_v2.md` | Export report [M]: size of `model_edge.h` in KB, number of nodes, C/Python parity |

Run (repo root, after `python 02_Code_Source/ia/training/train_edge_v2.py`):

```bash
python 02_Code_Source/ia/quantization/export_edge_model.py      # needs g++ (or clang as g++) for the parity check
```

Pass: `parity C vs Python on validation: 2496/2496 identical predictions` and `EXPORT: PASS`.

**Compression method:** pruning, i.e. fewer and shallower trees (8 trees, depth ≤ 6) instead of the 100-tree, full-depth reference. The F1 loss is measured on validation in `ia/training/results_edge_v2_val.md` (CdC 4.3).

**Not int8.** The CdC lists an int8-quantized Edge model. This export is a compressed tree ensemble with float32 thresholds; it is **not** quantized (README P25). int8 / TFLite (F.6 path 2) stays a target and is never claimed in the report.

**Why not micromlgen** (decision of 14 Dec, `04_Donnees/dataset_documentation/decisions.md`): micromlgen 1.1.28 (2022) is not in the pinned requirements and could not be installed in our checked environment, and its random forest uses a majority vote while scikit-learn averages the tree probabilities, so the two can disagree. `export_edge_model.py` generates the same kind of C (one `if/else` per node, constants only, no allocation) and reproduces scikit-learn exactly (float32 thresholds rounded down, probabilities summed in double).
