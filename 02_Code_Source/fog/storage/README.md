# Fog: local storage (`store.py`)

SQLite, one file (default `fog/storage/fog.sqlite`, git-ignored). Tables:
- `telemetry` (with `valid` and `d_hat`);
- `alert`;
- `status`;
- `fog_state` (every decision);
- `reject` (topic, reason, raw payload).

The Fog keeps everything locally, so it keeps working without the Cloud. This is the store-and-forward source for Jalon 3 (Cloud FastAPI).

The Fog service is in `../service/fog_service.py`:
```bash
python 02_Code_Source/fog/service/fog_service.py --host localhost --local          # Docker broker, fog21 from .env
python 02_Code_Source/fog/service/fog_service.py --host broker.emqx.io --read-only # option A: listen only (P21)
```
