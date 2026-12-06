# ia/training

Gantt task 6.2 (29 Nov → 13 Dec): baseline and advanced models, trained on the Cloud side from dataset v2 (`04_Donnees/`), loaded with `ia/data_preprocessing/dataset_io.py` (train/validation/test split already fixed, leakage-free).

**Status 6 Dec 2026: in progress** (started for Jalon 2; finished for Jalon 3).

| Done | File |
|---|---|
| Edge shock detector and Edge sensor-fault detector, on the 4 Edge features (`rms_g, peak_g, crest, f_hz`): reference rule (firmware), baseline (logistic regression), advanced (random forest, 8 trees, depth 6). Fit on train, scored on validation. | `train_edge_v2.py` |
| Results [M] on synthetic data, validation only | `results_edge_v2_val.md` |
| Model files (regenerable, git-ignored) | `models/*.joblib` |

Run (from the repo root): `python 02_Code_Source/ia/training/train_edge_v2.py`. Needs `scikit-learn` and `joblib` (`requirements.txt`).

Not done yet:
- Fog structural-state model, baseline vs advanced (label_rule.md section 4.5).
- Model choice on validation, then one final score on the test split.
- Compression and export for the Edge (task 6.3), with the accuracy loss measured.
