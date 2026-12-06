# ia/data_preprocessing: feature reference and dataset loader

Python reference for the Edge features (contract section 4.4). The ESP32 firmware (`edge/features_edge.h`) must give the same numbers: this is checked by IT-8.

| File | Role |
|---|---|
| `features.py` | Shared feature code: `rms_g`, `peak_g`, `crest`, `f_hz` on one 256-sample window (Hann + FFT + log-parabola, band 1–20 Hz). Constants come from `contract/params.json` |
| `features_reference.py` | Independent second implementation, used to cross-check `features.py` |
| `params_loader.py` | Single reader of `contract/params.json`; fails loudly if a key is missing |
| `dataset_io.py` | Single loader for datasets v1/v2 (schema-validated), label flags, leakage-safe `X, y` selection |
| `check_vectors.py` | Compares `features.py` or C++ results with the test vectors (PASS/FAIL per vector) |
| `test_vectors.json`, `test_vectors_extra.json` | 45 reference windows with expected features (IT-8 input; README P4 explains the name clash) |
| `sim_resolution_test.py` | Small study of the frequency resolution of the estimator |

```bash
cd 02_Code_Source/ia/data_preprocessing && python check_vectors.py    # expected: all PASS
```
