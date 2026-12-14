# ia/data_preprocessing: feature reference and dataset loader

Python reference for the Edge features (contract section 4.4). The ESP32 firmware (`edge/features_edge.h`) must give the same numbers: this is checked by IT-8.

| File | Role |
|---|---|
| `features.py` | Shared feature code: `rms_g`, `peak_g`, `crest`, `f_hz` on one 256-sample window (Hann + FFT + log-parabola, band 1–20 Hz). Constants come from `contract/params.json` |
| `features_reference.py` | Independent second implementation, used to cross-check `features.py` |
| `params_loader.py` | Single reader of `contract/params.json`; fails loudly if a key is missing |
| `dataset_io.py` | Single loader for datasets v1/v2/v3 (schema-validated; `v3_avg4`, `v3_alpha_pos` share the v3 schema), label flags (`device_invalid` for v3), leakage-safe `X, y` selection |
| `fog_dataset.py` | **Jalon 3 D3 (Alae's part): Fog model data.** Replays dataset v3 rows as telemetries through `fog/anomaly_detection/fog_features.py` (the Fog's own code), compensation fitted on train, scoring rows (`ready`, no fault), `xy(with_crack=...)`, label_rule 4.8 subsets, reference rule. `python fog_dataset.py` prints the rule on validation (macro-F1 0.898 [M-syn]) |
| `check_vectors.py` | Compares `features.py` or C++ results with the test vectors (PASS/FAIL per vector) |
| `test_vectors.json`, `test_vectors_extra.json` | 45 reference windows with expected features (IT-8 input; README P4 explains the name clash) |
| `sim_resolution_test.py` | Small study of the frequency resolution of the estimator |

```bash
cd 02_Code_Source/ia/data_preprocessing && python check_vectors.py    # expected: all PASS
```
