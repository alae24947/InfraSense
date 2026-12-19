# Contract — InfraSense Cloud API (task B4)

This README publishes the route list, the JSON bodies (request examples), and the fake model
version for the Cloud API. Teams code against this contract.

> The files in `contract/schemas/` and `contract/examples/` are adopted from the
> reference branch (`origin/j3/D3-D4-D8-fog-model`) if absent.

## Routes

| Route | Method | Auth | Description |
|---|---|---|---|
| `/health` | GET | none | `{"ok": true}` |
| `/api/mesures` | POST | `X-API-Key` | Body = telemetry message (contract schema) |
| `/api/alertes` | POST | `X-API-Key` | Body = alert message (contract schema) |
| `/api/etat` | GET | `X-API-Key` | Optional `?bldg=`; latest message per building (or for the given building) |
| `/api/modele/latest` | GET | `X-API-Key` | Serves the model file, with version in header `X-Model-Version: fog-vN` |

Auth: header `X-API-Key`, value from `.env` (`CLOUD_API_KEY`). Missing or wrong key → 401.

## JSON bodies

### POST /api/mesures — telemetry

Example (`contract/examples/telemetry.json`):

```json
{"schema":1,"node":"node1","bldg":"building1","seq":42,"ts_ms":1796457600000,"fw":"edge-0.1.0","rms_g":0.00424,"peak_g":0.006109,"crest":1.440824,"f_hz":6.839337,"t_c":20.0,"rh":55.0,"crack_mm":0.42,"flags":32,"n_win":4,"overflow":0,"sim":{"f_sim_hz":6.84,"d":0.0,"a_rms_g":0.004}}
```

Schema: `contract/schemas/telemetry.schema.json`

### POST /api/alertes — alert

Example (`contract/examples/alert.json`):

```json
{"schema":1,"node":"node1","bldg":"building1","seq":3,"ts_ms":1796457612340,"type":"shock","value":0.152,"threshold":0.05,"latency_us":850,"flags":48}
```

Schema: `contract/schemas/alert.schema.json`

### GET /api/etat

Returns the latest stored message per building (or the one for `?bldg=`).

### GET /api/modele/latest

Serves the model file (`fog_vN.joblib`), with header `X-Model-Version: fog-vN`.

## Fake model version

Version factice: `fog-v0`. Models folder layout:

```
fog_v0.joblib
fog_v0.json
metadata.json        # copy of the latest fog_vN.json
```

`metadata.json` follows `contract/schemas/fog_model_metadata.schema.json` (format `fog-model-1`).
