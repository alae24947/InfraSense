# Fog: local storage (`store.py`)

SQLite, one file (default `fog/storage/fog.sqlite`, git-ignored). Tables:
- `telemetry` (with `valid` and `d_hat`);
- `alert`;
- `status`;
- `fog_state` (every decision);
- `reject` (topic, reason, raw payload);
- `outbox` (Jalon 3, D6): messages waiting for the Cloud. A row leaves the queue (`sent = 1`) only when the Cloud API answers 2xx; `tries` and `last_error` show the failed attempts.

The Fog keeps everything locally, so it keeps working without the Cloud. With `CLOUD_URL` set, `../service/cloud_sender.py` sends the outbox to the Cloud API and retries while the Cloud is down (store-and-forward). The API rules are in `../../contract/README.md`, section "Fog → Cloud REST".

A thread lock protects the SQLite connection, since the MQTT callbacks and the Cloud sender both use it.

The Fog service is in `../service/fog_service.py`:
```bash
python 02_Code_Source/fog/service/fog_service.py --host localhost --local          # Docker broker, fog21 from .env
python 02_Code_Source/fog/service/fog_service.py --host broker.emqx.io --read-only # option A: listen only (P21)
python 02_Code_Source/fog/service/fog_service.py --local --cloud-url http://localhost:8000   # + Cloud API (D6) + model update (D9)
```

What goes in the outbox (D6): every **accepted** telemetry, alert and status (validated, not a QoS 1 duplicate) and every Fog decision, sent to `POST /api/mesures`, `/api/alertes`, `/api/statuts`, `/api/etats` with `X-Message-Id`. Model update (D9): `../service/model_updater.py`.

Tests:
- `python 02_Code_Source/scripts/test_fog_cloud_chain.py`: the REAL Cloud API + the Fog code, Cloud stopped mid-stream, nothing lost or doubled, model update and tampered model (11 checks);
- `bash 02_Code_Source/scripts/test_cloud_restart.sh`: the Docker stack, Cloud container stopped 2 minutes (D6 "fini quand").

A message the Cloud refuses for its content (HTTP 400/413/422) is set aside (`sent = 2`, error kept in `last_error`) so it cannot block the queue; a wrong key (401) or route (404) keeps the messages waiting.

Test of the Fog → Cloud link without the real Cloud (11 checks, including a Cloud outage and a refused message):
```bash
python 02_Code_Source/scripts/test_cloud_outbox.py
```

Manual test with a fake Cloud in a second terminal:
```bash
python 02_Code_Source/scripts/fake_cloud_api.py --port 8000 --api-key test-key   # terminal 1; Ctrl+C = Cloud down
curl http://localhost:8000/count                                                  # what arrived
```
