# Cloud: database (B4, extended D6)

SQLite (`db.py`), one file (`DB_PATH`, Docker: `/data/cloud.db` in the `cloud-data` volume; never in Git: `*.sqlite`/`*.db` are local).

| Table | Content | Unique (dedup) |
|---|---|---|
| `mesures` | telemetry forwarded by the Fog | `msg_id`; (bldg, seq, ts_ms) |
| `alertes` | Edge alerts | `msg_id`; (bldg, seq, ts_ms) |
| `etats` | Fog decisions (state, f_comp_hz, model_version) | `msg_id`; (bldg, ts_ms) |
| `statuts` | Edge online/offline (fw, model) | `msg_id` |

Every row keeps the full JSON payload and `received_ms` (time of arrival in the Cloud: "Fog active" on the dashboard). A database created by the first B4 version is migrated at start (columns `msg_id`, `received_ms` added).
