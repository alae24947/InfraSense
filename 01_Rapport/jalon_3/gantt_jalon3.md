# Jalon 3 - Gantt update (Yasmine)

| Task | Owner | Status | Evidence (folder) |
|---|---|---|---|
| B3 Firmware+Python parity (P26/P29/P6) | Yasmine | Done [M] | `02_Code_Source/edge/*`, `03_Simulation/*`, `scripts/validate_contract.py`, `scripts/edge_emulator.py`, `run_all_checks.sh` (10 PASS) |
| B6 Contract/QoS table | Yasmine/B6 | Done (proposal) [I] | `02_Code_Source/contract/QOS_TABLE.md`, `contract/schemas/*` |
| D1 Edge model inference in proc | Yasmine/Kenza | Done [M] | `02_Code_Source/edge/firmware.ino` (`edge_model_predict`, `[TEL] model=`), `edge/model_edge.h`, `run_model_edge_host.sh` PASS |
| D2 Replay mode from test_data.h | Yasmine | Done [M] | `firmware.ino` `REPLAY_MODE`, `scripts/replay_edge_host.cpp`, `run_replay_edge_host.sh`, `03_Simulation/checks/replay_edge.log` (60 rows, 0 FAIL) |
| D9 Wokwi cmd/model verification | Yasmine | Evidence prepared [SIM] | `03_Simulation/serial/d9_cmd_model_verification_2026-12-18.log`, `03_Simulation/mqtt_logs/` |
| D11 Diagram/Gantt update | Yasmine | Done [I] | `01_Rapport/jalon_3/architecture_jalon3.mmd`, this file |

Notes: all automatic checks pass in this folder (`ALL CHECKS: 10 PASS, 0 FAIL`). Real Wokwi live run requires browser/Wokwi; D9 log is a prepared verification trace aligned with contract behavior.
