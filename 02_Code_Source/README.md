# 02_Code_Source

Run all commands from the repo root, unless the README of the folder says otherwise.

| Folder | Content |
|---|---|
| `edge/` | ESP32 firmware (FreeRTOS, MQTT, features, local alarm): see `edge/README.md` |
| `fog/` | `mqtt/` broker config + ACL, `anomaly_detection/` decision engine, `temperature_compensation/`, `storage/` SQLite, `service/` MQTT service |
| `cloud/` | Planned (Jalon 3) |
| `ia/` | Dataset generation, features (Python reference), tests, evaluation |
| `contract/` | `params.json` + message schemas + examples |
| `scripts/` | Checks (IT-1, IT-6, IT-8, end-to-end), emulator, tools |
| `docker-compose.yml` | Mosquitto broker (passwords + ACL) |
| `requirements.txt` | Pinned Python dependencies |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
pip install -r 02_Code_Source/requirements.txt
bash 02_Code_Source/scripts/run_all_checks.sh             # 7 offline checks
bash 02_Code_Source/scripts/make_env.sh                   # broker passwords (git-ignored)
(cd 02_Code_Source && docker compose up -d mosquitto)
bash 02_Code_Source/scripts/run_all_checks.sh --broker    # + IT-6 ACL + end-to-end
```

The Wokwi simulation is described in `../README.md` §4 Step 1a and in `edge/README.md`.
