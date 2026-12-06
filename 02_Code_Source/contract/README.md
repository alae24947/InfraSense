# Contract (interface between Edge, Fog and Cloud)

| File | Content | Status |
|---|---|---|
| `params.json` | Feature computation (contract v2: Hann symmetric + log-parabola, band 1–20 Hz) | [C], owner Sabrina |
| `schemas/*.schema.json` | JSON Schema (draft 2020-12) of each MQTT message, schema 1 | **Proposal**, to approve (README Step 2) |
| `examples/*.json` | One valid example per message | Proposal |

## Topics (prefix `m2i2a/equipe21/<bldg>/`, bldg = `building1` | `building2`)

| Topic | Direction | QoS | Retained | Schema |
|---|---|---|---|---|
| `telemetry` | Edge → Fog | 0 | no | `telemetry.schema.json` (every 4 windows ≈ 10.24 s) |
| `alert` | Edge → Fog | 1 | no | `alert.schema.json` (`shock`, `crack_jump`, `test`) |
| `status` | Edge → all | 1 | yes | `status.schema.json` (`online`; `offline` = Last Will) |
| `cmd/model` | Fog → Edge | 1 | yes | `cmd_model.schema.json` (Edge applies it only if valid **and** newer, P20) |
| `fog/state` | Fog → Cloud/dashboard | 1 | yes | `fog_state.schema.json` (0 Normal, 1 Surveillance, 2 Danger) |

Field names reuse the dataset columns (`bldg, ts_ms, t_c, rh, crack_mm, rms_g, peak_g, crest, f_hz`). The models can consume messages without renaming. Flag bits are defined in `schemas/common.schema.json` and `../edge/README.md`.

## Rules a schema can't express (checked by `scripts/validate_contract.py`)

- The topic's `<bldg>` equals the message's `bldg`.
- `crest = peak_g / rms_g`, within the contract tolerance.
- A degenerate window (`rms_g < min_rms_g`) has `crest = 0` and `f_hz = 0`.
- `f_hz` lies in the 1–20 Hz band ± 0.2 Hz (P5, until the v3 clamp).
- The `sim` block is present if and only if flag bit 5 is set.
- `t_c`/`rh` are null if and only if flag bit 1 is set.
- A shock alert's `value` is ≥ its `threshold`.
- In logs, `seq` order is checked per node and topic (duplicates are warned).

## IT-1

```bash
python 02_Code_Source/scripts/validate_contract.py                 # self-test: 28 checks, all PASS [M]
python 02_Code_Source/scripts/validate_contract.py --log sub.log   # a mosquitto_sub -v capture
```
- **Self-test** (28 checks): the 6 examples and a degenerate window must be accepted, 20 broken messages must be rejected, and the topic parser is checked.
- **Log mode**: rejected `cmd/model` lines don't fail the run, since a stranger can publish on a public broker. Add `--strict` to count them.

## v3 proposals (to decide in Step 2)

1. Clamp the log-parabola offset to [−0.5, 0.5] (P5). `features_edge.h` has `FEAT_CLAMP_DELTA`; all 45 vectors pass with it [M].
2. Flag bit 5 (synthetic).
3. The `sim` block.
4. Average 4 spectra per telemetry.
5. `resid_rel` + Fog thresholds in `params.json`.
6. Dataset columns `fault_type`, `fault_sensor`, `d_true`.
7. Decision IDs.
