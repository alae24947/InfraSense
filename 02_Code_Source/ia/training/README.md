# ia/training

Gantt task 6.2 (baseline and advanced models) and the Edge part of Jalon 3 task B2. Models are trained on the Cloud side from dataset v2 (`04_Donnees/`), loaded with `ia/data_preprocessing/dataset_io.py` (train/validation/test split fixed, leakage-free).

| File | Role |
|---|---|
| `inspect_edge_data.py` | Read-only checks before training: the 4 Edge features in contract order, no forbidden input, no missing value, splits in time order with gaps, no row copied across splits, `test_data.h` from test only (10 checks) |
| `train_edge_v2.py` | Edge shock and sensor-fault detectors on the 4 Edge features (`rms_g, peak_g, crest, f_hz`): firmware rule, logistic regression, compressed random forest (8 trees, depth 6); plus the 100-tree reference forest and the **compression loss** (B2, CdC 4.3) over 5 seeds. Fit on train, scored on **validation** only |
| `results_edge_v2_val.md` | Validation results [M] (synthetic data) |
| `evaluate_edge_test.py` | The **single** evaluation on the **test** split (B2). Refuses to run twice; `--dry-run` runs the same pipeline on validation and writes nothing |
| `results_edge_v2_test.md` | Test results [M]: the models, the exported C model (same predictions as Python) and the 60 rows of `edge/test_data.h` |
| `evaluate_edge_decision.py` | Jalon 3 option B: how the Edge alarm combines the firmware rule and the forest (rule only / model only / OR / AND), chosen on validation, test reported only. Uses the exported C model (`g++` or Docker `gcc:14`) |
| `results_edge_decision_v2.md` | Its results [M]: rule OR model chosen (recall 0.992 on validation, the rule's false alarms are sensor-fault windows) |
| `models/*.joblib` | Model files (regenerable, git-ignored) |
| `retrain.py` | **Jalon 3 D8 (part):** re-trains the **Fog** state model on dataset v3 (+ optional labelled `--extra-csv`, train only), validation scores only, refuses a validation macro-F1 drop > 0.02 unless `--force`, writes `fog_vN.joblib` + `fog_vN.json` + `metadata.json` (contract `fog_model_metadata.schema.json`) in `02_Code_Source/cloud/models/` (provisional folder, to agree with B4) |
| `fog_model_config.json` | Estimator, K, L, gate, `with_crack` read by `retrain.py`. Written by `select_fog_model.py` (D3): gradient boosting, without crack_mm, K = 12, L = 36, gate device |
| `select_fog_model.py` | **Jalon 3 D3 (part):** Fog state model chosen on **validation** among the rule (median K), random forest and gradient boosting, with and without crack_mm, K ∈ {6, 12, 24} (the K recalibration at 10.24 s, D4). Rule fixed in advance: best macro-F1 with H1 ≤ 5 %. Writes `fog_model_config.json` and `results_fog_state_v3_val.md` |
| `evaluate_fog_model_test.py` | **D3:** the **single** test evaluation of the chosen Fog model (+ ablation with/without crack_mm, the rule, subsets benign_crack / no_crack_gauge) → `results_fog_state_v3_test.md`. Refuses to run twice; `--dry-run` on validation |
| `retrain_criterion.py` | **Jalon 3 D8 (part):** WHEN to retrain, from unlabelled Cloud telemetry, per building: C1a temperature-dependent drift of the compensated frequency → RETRAIN; C1b constant baseline offset → CHECK (may be damage, never an automatic retraining); C2 > 10 % of telemetries outside the training temperatures → RETRAIN; C3 valid_frac < 0.8 → MAINTENANCE. Thresholds justified in the file; `--study` writes `results_retrain_criterion_v3.md` (validation + drift scenarios), `--csv` decides on received data |

Run, in this order (repo root, `.venv` active):

```bash
python 02_Code_Source/ia/training/inspect_edge_data.py             # 10/10 PASS
python 02_Code_Source/ia/training/train_edge_v2.py                 # validation results + models/*.joblib
python 02_Code_Source/ia/quantization/export_edge_model.py         # edge/model_edge.h + C/Python parity
python 02_Code_Source/ia/training/evaluate_edge_test.py --dry-run  # checks the pipeline on validation
python 02_Code_Source/ia/training/evaluate_edge_test.py            # ONCE: the test score
```

Protocol (label_rule.md section 4): every choice (model, depth, number of trees, threshold) is made on validation before the test run; test is used once; no change of model after seeing test.

Fog structural-state model (D3, D4, D8), dataset v3 (`generate_v3.py`, the 3 variants), in this order:

```bash
python 02_Code_Source/ia/training/select_fog_model.py                     # D3: choice on validation -> fog_model_config.json
python 02_Code_Source/ia/training/evaluate_fog_model_test.py --dry-run    # pipeline check on validation
python 02_Code_Source/ia/training/evaluate_fog_model_test.py              # ONCE: the test score
python 02_Code_Source/ia/training/retrain.py --dry-run                    # trains and prints validation scores, writes nothing
python 02_Code_Source/ia/training/retrain.py --reason "D3: first model"   # -> MODELS_DIR/fog_v1.* (git-ignored)
python 02_Code_Source/ia/training/retrain_criterion.py --study            # D8: criterion on validation + drift scenarios
```

The Fog service loads the latest model of `MODELS_DIR` at start (`fog/anomaly_detection/fog_engine.py`, D4); without one it keeps the median rule.
