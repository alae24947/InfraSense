# Scripts (checks, tools, emulators)

Run from the repo root. **Windows:** use Git Bash for `.sh` files, and `.venv\Scripts\python` for Python.

| Script | What | Result 6 Dec 2026 |
|---|---|---|
| `run_all_checks.sh [--broker]` | Every check below, logs to `03_Simulation/checks/` | 9/9 PASS [M] |
| `validate_contract.py [--log F] [--strict]` | IT-1: schemas + semantic rules | 28/28 [M] |
| `run_it8_host.sh [0\|1] [float\|double]` | IT-8 desktop: `edge/features_edge.h` vs `features.py`, per vector file (P4). g++ or Docker `gcc:14` | 44 PASS + 1 INFO [M] |
| `run_edge_logic_host.sh` | Edge logic (`edge_logic.h`) host test + IT-1 on its messages | 33 PASS [M] |
| `test_fog_engine.py` | Fog decision unit test | 10/10 [M] |
| `test_fog_model_pipeline.py` | Jalon 3 D3/D8: same features in training and in the Fog (parity with `fog_engine.py`), causality, `fog_dataset` splits, model format, `retrain.py` versioning and refusal. Needs `04_Donnees/dataset_v3.csv` | 18/18 [M-syn] (14 Dec) |
| `make_env.sh [--force]` | `.env` + broker `passwd` (random, git-ignored) | — |
| `test_broker_acl.sh` | IT-6 on the Docker broker | 6/6 [M] |
| `test_e2e_local.sh` | Emulated Edge → broker → Fog → viewer, + IT-1 | 7/7 [M] |
| `edge_emulator.py` | Python Edge (same injection + `features.py`) | — |
| `sync_wokwi.sh [--check]` | Copies `edge/` → `03_Simulation/` (wokwi.com files) | in sync |
| `make_it8_vectors_h.py`, `it8_serial_check.py` | On-device IT-8 (`pio run -e it8`) | 44 PASS + 1 INFO, 0 FAIL [I] (`03_Simulation/it8/serial_device.txt`) |
| `check_wokwi_evidence.py` | Wokwi evidence of `03_Simulation/`: required serial lines, broker log (+ IT-1, only the known P5 rejection tolerated), chronogram, on-device IT-8 | COMPLETE: 27 PASS + 1 INFO (no video, by decision) |
| `plot_chronogram.py` | `[TR]` serial trace → SVG chronogram (whole trace, or a zoom with `--start-ms`/`--ms`) + per-task stats, acq jitter, preemptions of `proc` | run on the real Wokwi trace (6 Dec 2026, 492 events): `03_Simulation/chronogram/` |
