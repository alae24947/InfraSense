# 02_Code_Source

Run all commands from the repo root, unless the README of the folder says otherwise.

| Folder | Content |
|---|---|
| `edge/` | ESP32 firmware (FreeRTOS, MQTT, features, local alarm): see `edge/README.md` |
| `fog/` | `mqtt/` broker config + ACL, `anomaly_detection/` decision engine, `temperature_compensation/`, `storage/` SQLite, `service/` MQTT service |
| `cloud/` | Cloud API (FastAPI + SQLite), dashboard (Streamlit), models folder: see `cloud/*/README.md` |
| `ia/` | Dataset generation, features (Python reference), tests, evaluation |
| `contract/` | `params.json` + message schemas + examples |
| `scripts/` | Checks (IT-1, IT-6, IT-8, end-to-end), emulator, tools |
| `docker-compose.yml` | Mosquitto (passwords + ACL + TLS 8883), Fog, Cloud API (:8000), dashboard (:8501) |
| `requirements.txt` | Pinned Python dependencies |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
pip install -r 02_Code_Source/requirements.txt
bash 02_Code_Source/scripts/run_all_checks.sh             # 17 offline checks (24 with --docker --restart)
bash 02_Code_Source/scripts/make_env.sh                   # broker passwords (git-ignored)
(cd 02_Code_Source && docker compose up -d mosquitto)
bash 02_Code_Source/scripts/run_all_checks.sh --broker    # + IT-6 ACL + end-to-end
bash 02_Code_Source/scripts/gen_certs.sh                  # TLS certificates (git-ignored)
bash 02_Code_Source/scripts/run_all_checks.sh --docker    # D10: whole stack in Docker, TLS/API refusals, E2E, logs
```
Whole chain (Jalon 3): `cd 02_Code_Source && docker compose up -d --build`: Edge (Wokwi or `scripts/edge_emulator.py`) → Mosquitto → Fog (decision, outbox) → Cloud API → dashboard http://localhost:8501. Model update (D9): `python 02_Code_Source/scripts/d9_model_update_demo.py`.

The Wokwi simulation is described in `../README.md` §4 Step 1a and in `edge/README.md`.
