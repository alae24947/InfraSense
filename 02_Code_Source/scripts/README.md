# Scripts (checks, tools, emulators)

Run from the repo root. **Windows:** use Git Bash for `.sh` files, and `.venv\Scripts\python` for Python.

| Script | What | Result 6 Dec 2026 |
|---|---|---|
| `run_all_checks.sh [--broker \| --docker [--restart]]` | Every check below, logs to `03_Simulation/checks/`. `--docker` (D10): builds and starts the 4 containers, waits until healthy, IT-6, TLS, API refusals, E2E Docker, `docker compose logs` → `03_Simulation/mqtt_logs/2026-12-20_j3/`; `--restart` adds the D6 Cloud outage test | 9/9 PASS [M] (6 Dec) |
| `validate_contract.py [--log F] [--strict]` | IT-1: schemas + semantic rules | 28/28 [M] |
| `run_it8_host.sh [0\|1] [float\|double]` | IT-8 desktop: `edge/features_edge.h` vs `features.py`, per vector file (P4). g++ or Docker `gcc:14` | 44 PASS + 1 INFO [M] |
| `run_edge_logic_host.sh` | Edge logic (`edge_logic.h`) host test + IT-1 on its messages | 33 PASS [M] |
| `test_fog_engine.py` | Fog decision unit test | 10/10 [M] |
| `test_fog_model_pipeline.py` | Jalon 3 D3/D8: same features in training and in the Fog (parity with `fog_engine.py`), causality, `fog_dataset` splits, model format, `retrain.py` versioning and refusal. Needs `04_Donnees/dataset_v3.csv` | 18/18 [M-syn] (14 Dec) |
| `test_cloud_outbox.py` | D6: SQLite outbox + sender against `fake_cloud_api.py` (key, retry, order, Cloud outage) | 10/10 [M] (19 Dec) |
| `test_fog_cloud_chain.py` | D6 + D9 with the REAL Cloud API in uvicorn: Cloud stopped mid-stream (nothing lost, nothing doubled), `model_version` stored, fog-v1 → fog-v2 hot swap, Edge parameters → `cmd/model`, tampered model refused | 10/10 [M-syn] (19 Dec) |
| `test_api_refus.py [--inprocess \| --url U]` | D10: every protected route, no / wrong / empty key → 401, right key accepted | 32/32 [M] (19 Dec, in-process) |
| `test_cloud_restart.sh [OUT] [OUTAGE_S]` | D6 "fini quand": Cloud container stopped 120 s during a 4 min stream, Cloud rows = Fog outbox rows, outbox empty | needs Docker |
| `docker_up_wait.sh` (Kenza) | D10: `docker compose up -d --build`, waits until the 4 services are healthy and stay so (crash-loop guard) | needs Docker |
| `test_tls_refusal.py` (Kenza) | D10: on 8883, TLS without the InfraSense CA, plain TCP and a wrong password are refused; right CA + password connects (control) | 4/4 [M] |
| `test_e2e_docker.sh` (Kenza) | D10: emulator → Mosquitto → Fog container → Cloud API → dashboard health | needs the stack |
| `check_cloud_data.py [--url U]` | D6 on the containers: the Cloud holds the Fog's telemetry, alerts and states (`/api/compteurs`, `/api/etat`) | needs the stack |
| `d9_model_update_demo.py` | D9: publishes a new Fog model + newer Edge parameters on the Cloud, waits for the Fog to switch | needs the stack |
| `fake_cloud_api.py` | Stand-in Cloud (stdlib) for `test_cloud_outbox.py` | — |
| `make_env.sh [--force]` | `.env` + broker `passwd` (random, git-ignored) | — |
| `test_broker_acl.sh` | IT-6 on the Docker broker | 6/6 [M] |
| `test_e2e_local.sh` | Emulated Edge → broker → Fog → viewer, + IT-1 | 7/7 [M] |
| `edge_emulator.py` | Python Edge (same injection + `features.py`) | — |
| `sync_wokwi.sh [--check]` | Copies `edge/` → `03_Simulation/` (wokwi.com files) | in sync |
| `make_it8_vectors_h.py`, `it8_serial_check.py` | On-device IT-8 (`pio run -e it8`) | 44 PASS + 1 INFO, 0 FAIL [I] (`03_Simulation/it8/serial_device.txt`) |
| `check_wokwi_evidence.py` | Wokwi evidence of `03_Simulation/`: required serial lines, broker log (+ IT-1, only the known P5 rejection tolerated), chronogram, on-device IT-8 | COMPLETE: 27 PASS + 1 INFO (no video, by decision) |
| `plot_chronogram.py` | `[TR]` serial trace → SVG chronogram (whole trace, or a zoom with `--start-ms`/`--ms`) + per-task stats, acq jitter, preemptions of `proc` | run on the real Wokwi trace (6 Dec 2026, 492 events): `03_Simulation/chronogram/` |

**`--docker` on Windows: stop any local Mosquitto first.** A Mosquitto installed as a Windows service listens on
`localhost:1883` and takes the emulator's messages before Docker does: the Fog container then receives nothing and the
E2E / D6 restart checks fail (Cloud `+0`). Check with `Get-Service mosquitto`; stop it (admin PowerShell):
`Stop-Service mosquitto` (and `Set-Service mosquitto -StartupType Manual` to keep it off after a reboot).
