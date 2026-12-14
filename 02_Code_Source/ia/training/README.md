# ia/training

Gantt task 6.2 (baseline and advanced models) and the Edge part of Jalon 3 task B2. Models are trained on the Cloud side from dataset v2 (`04_Donnees/`), loaded with `ia/data_preprocessing/dataset_io.py` (train/validation/test split fixed, leakage-free).

| File | Role |
|---|---|
| `inspect_edge_data.py` | Read-only checks before training: the 4 Edge features in contract order, no forbidden input, no missing value, splits in time order with gaps, no row copied across splits, `test_data.h` from test only (10 checks) |
| `train_edge_v2.py` | Edge shock and sensor-fault detectors on the 4 Edge features (`rms_g, peak_g, crest, f_hz`): firmware rule, logistic regression, compressed random forest (8 trees, depth 6); plus the 100-tree reference forest and the **compression loss** (B2, CdC 4.3) over 5 seeds. Fit on train, scored on **validation** only |
| `results_edge_v2_val.md` | Validation results [M] (synthetic data) |
| `evaluate_edge_test.py` | The **single** evaluation on the **test** split (B2). Refuses to run twice; `--dry-run` runs the same pipeline on validation and writes nothing |
| `results_edge_v2_test.md` | Test results [M]: the models, the exported C model (same predictions as Python) and the 60 rows of `edge/test_data.h` |
| `models/*.joblib` | Model files (regenerable, git-ignored) |
| `retrain.py` | **Jalon 3 D8 (Alae's part):** re-trains the **Fog** state model on dataset v3 (+ optional labelled `--extra-csv`, train only), validation scores only, refuses a validation macro-F1 drop > 0.02 unless `--force`, writes `fog_vN.joblib` + `fog_vN.json` + `metadata.json` (contract `fog_model_metadata.schema.json`) in `02_Code_Source/cloud/models/` (provisional folder, to agree with Kaouther, B4) |
| `fog_model_config.json` | Estimator, K, L, gate, `with_crack` read by `retrain.py`. **Placeholder** (random forest, not tuned: validation macro-F1 0.896 vs 0.898 for the median rule [M-syn]) until Maroua's D3 selection replaces it |

Run, in this order (repo root, `.venv` active):

```bash
python 02_Code_Source/ia/training/inspect_edge_data.py             # 10/10 PASS
python 02_Code_Source/ia/training/train_edge_v2.py                 # validation results + models/*.joblib
python 02_Code_Source/ia/quantization/export_edge_model.py         # edge/model_edge.h + C/Python parity
python 02_Code_Source/ia/training/evaluate_edge_test.py --dry-run  # checks the pipeline on validation
python 02_Code_Source/ia/training/evaluate_edge_test.py            # ONCE: the test score
```

Protocol (label_rule.md section 4): every choice (model, depth, number of trees, threshold) is made on validation before the test run; test is used once; no change of model after seeing test.

Fog structural-state model (D3): data, features and splits are ready (`ia/data_preprocessing/fog_dataset.py`), the model format is in `contract/README.md`. Still to do by Maroua: the model selection on validation and the single test score (D3), and the retraining criterion (D8).

```bash
python 02_Code_Source/ia/training/retrain.py --dry-run                    # trains and prints validation scores, writes nothing
python 02_Code_Source/ia/training/retrain.py --reason "first model"       # -> 02_Code_Source/cloud/models/fog_v1.*
```
