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

Edge side (ESP32 prints `[CMD] applied edge-0.2.1`, `status.model` changes) needs Wokwi: the firmware role, see the report D9.

## Edge side on Wokwi (same day) [M]

Firmware `pio run -e public` run with Wokwi CLI; a Fog on `broker.emqx.io` linked to the Cloud container:
`python 02_Code_Source/fog/service/fog_service.py --host broker.emqx.io --cloud-url http://localhost:8000`.

| File | Shows |
|---|---|
| `../../serial/d9_wokwi_cmd_model.txt` | ESP32: `[CMD] applied edge-0.2.1 shock_g=0.060`, `[CMD] status re-published model=edge-0.2.1` |
| `fog_public_broker.log` | Fog: Edge `online` with `model edge-0.2.0` -> parameters re-sent; next status shows `model edge-0.2.1` |
| `api_couches_after_wokwi.json` | Cloud: Edge `edge-0.2.1`, Fog `fog-v1`, Edge params `edge-0.2.1` |

`broker.emqx.io` no longer keeps retained messages (checked: QoS 1 retained publish acknowledged, not served to a later
subscriber; `broker.hivemq.com` does). Hence the Fog re-sends the parameters to an Edge that comes online with an older
version. The line "Edge side needs Wokwi" above is done by this run.
