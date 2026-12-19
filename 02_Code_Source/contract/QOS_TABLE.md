# B6 - MQTT Contract / QoS table (Team 21, InfraSense)

Source of truth: `02_Code_Source/contract/schemas/*.schema.json` + `scripts/validate_contract.py`.  
Topic prefix: `m2i2a/equipe21/<bldg>/` (`bldg` = `building1` | `building2`).

| Topic | Direction | QoS | Retained | Schema | Trigger / rate | Notes |
|---|---|---:|:---:|---|---|---|
| `m2i2a/equipe21/<bldg>/telemetry` | Edge -> Fog | 0 | no | `telemetry.schema.json` | every `telemetry_every_n_windows` windows (default 4 x 2.56 s = 10.24 s) | Contract v3: `rms_g/peak_g/crest` = last window; `f_hz` = mean of 4 window spectra; `flags` = OR over windows. Degenerate window: `crest=0,f_hz=0`. P6/B3: dominant peak outside 1-20 Hz => `f_hz=0` and flag bit7 set. |
| `m2i2a/equipe21/<bldg>/alert` | Edge -> Fog | 1 | no | `alert.schema.json` | on event (`shock`, `crack_jump`, `test`) | QoS 1 (PUBACK). B3: log first attempt once, then final delivered/fail result; retry kept in queue. `value >= threshold` for shock. |
| `m2i2a/equipe21/<bldg>/status` | Edge -> all | 1 | yes | `status.schema.json` | on connect / state change; LWT on unexpected disconnect | Retained `online`; broker publishes retained `offline` LWT (`~1.5 x keepalive`). |
| `m2i2a/equipe21/<bldg>/cmd/model` | Fog/Cloud -> Edge | 1 | yes | `cmd_model.schema.json` | on model/param update | Edge applies only if JSON/schema valid AND version newer than running (P20). Unknown params rejected. |
| `m2i2a/equipe21/<bldg>/fog/state` | Fog -> Cloud/dashboard | 1 | yes | `fog_state.schema.json` | on new Fog decision/state publish | `state`: 0 Normal, 1 Surveillance, 2 Danger. Carries model/version context in payload metadata where applicable. |

## Flag bits (common.schema.json)

| Bit | Mask | Meaning |
|---:|---:|---|
| 0 | 1 | MPU6050 error |
| 1 | 2 | DHT22 error (`t_c/rh` null) |
| 2 | 4 | Crack gauge error / rail |
| 3 | 8 | Acquisition overflow |
| 4 | 16 | Shock in window |
| 5 | 32 | Synthetic vibration / test values (simulation) |
| 6 | 64 | Clock not synced (`ts_ms` = uptime) |
| 7 | 128 | Dominant frequency peak outside [1,20] Hz (B3/P6); `f_hz=0` when telemetry peak is out of band |

## REST (Kaouther / Cloud, B6 proposal)

| Endpoint | Method | Body schema / contract | Notes |
|---|---|---|---|
| `/api/modele/latest` | GET | Response: `fog_model_metadata.schema.json` (+ serves model file named by `file`) | Fog/Edge update chain reads metadata first; verify `sha256/size_bytes`. |
| `/api/modele/versions` | GET | Response: array of `fog_model_metadata.schema.json` objects | Version history (D8). |
| `/api/telemetry` | POST | Body: `telemetry.schema.json` | Optional HTTP ingest mirror; MQTT remains real-time source. |
| `/api/alerts` | POST | Body: `alert.schema.json` | Alert persistence path. |
| `/api/status` | POST | Body: `status.schema.json` | Node presence/history. |

Validation: `python 02_Code_Source/scripts/validate_contract.py` (self-test) and `--log` mode for captured MQTT logs.
