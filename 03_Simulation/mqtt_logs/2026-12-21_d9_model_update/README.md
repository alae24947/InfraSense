# D9 model update, Docker stack, 21 Dec 2026 [M]

Run: `python 02_Code_Source/scripts/d9_model_update_demo.py` on the stack (`docker compose up -d --build`).

| File | Shows |
|---|---|
| `d9_demo.log` | Cloud: `retrain.py` publishes `fog-v1` (sha256), `POST /api/modele/edge` `edge-0.2.1` -> 200 |
| `fog_model_log.txt` | Fog container: `median rule -> fog-v1 (sha256 ok, no restart)` then `cmd/model` published retained QoS 1 to building1 and building2 |
| `cmd_model_retained.txt` | `mosquitto_sub` as viewer21: the retained `cmd/model` `edge-0.2.1` on both buildings |
| `api_couches_after.json` | `/api/couches` after 15 emulated messages: Fog runs `fog-v1`, Cloud latest `fog-v1`, Edge params `edge-0.2.1` |

The demo printed "not yet" at 150 s only because the Fog had made no decision since the swap (no traffic):
`api_couches_after.json`, taken after 15 messages, shows `fog.model_version = fog-v1`.

Edge side (ESP32 prints `[CMD] applied edge-0.2.1`, `status.model` changes) needs Wokwi: Yasmine, see the report D9.
