# Dataset generation (Data role)

| Script | Output | Notes |
|---|---|---|
| `generate_v3.py` + `gen_config_v3.py` | `04_Donnees/dataset_v3.csv`, `_sequences.csv`, `dataset_v3_schema.json` | **Jalon 3 (B1): one row = one telemetry (10.24 s)**, telemetry fields + firmware `flags`; v2 design unchanged. `--spectra avg4` (4-spectra average), `--alpha-pos` (P23). See `04_Donnees/dataset_documentation/dataset_v3.md` |
| `generate_v2.py` + `gen_config_v2.py` | `04_Donnees/dataset_v2.csv`, `dataset_v2_sequences.csv` | **Evaluation dataset.** Stratified design; imports the v1 physics unchanged |
| `generate_v1.py` + `gen_config.py` | `04_Donnees/dataset_v1.csv` | Frozen; must stay byte-reproducible (do not edit `gen_config.py`) |
| `make_v0.py` | `04_Donnees/dataset_v0.csv` | Frozen, history only |
| `resolution_test.py` | prints tables | Can one window see a 0.15 Hz drop? Includes 4-spectra averaging |
| `make_test_data_h.py` | `../../edge/test_data.h` | ALA-7: 60 balanced test-split rows (normal/shock/fault) for the Edge, flash-budget guard (DD-9) |
| `make_test_vectors_extra.py` | `../data_preprocessing/test_vectors_extra.json` | 39 IT-8 vectors |

Run from this folder: `python generate_v2.py`, then `python generate_v3.py`, `python generate_v3.py --spectra avg4` and `python generate_v3.py --alpha-pos` (the v3 CSVs are git-ignored). Then run `python ../tests/run_data_tests.py` (20 tests).

Documentation, parameter register and decisions: `04_Donnees/dataset_documentation/` (README, label_rule, decisions).
Load the data with `../data_preprocessing/dataset_io.py`, which validates against `04_Donnees/dataset_v*_schema.json`.
