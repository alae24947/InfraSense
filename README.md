# InfraSense — Team 21

Structural-health monitoring prototype for the SEI2027 project.

The system detects shock and crack evolution on a simulated building node (ESP32
in Wokwi), sends telemetry/alerts over MQTT, aggregates them in the Fog layer,
and exposes results in the Cloud/dashboard layer.

## Repository map

| Path | Contents |
|---|---|
| `00_Equipe/` | team sheets and contributions |
| `01_Rapport/` | report |
| `02_Code_Source/contract/` | frozen interface contract (`params.json`) |
| `02_Code_Source/edge/` | ESP32 / FreeRTOS firmware and Wokwi configuration |
| `02_Code_Source/ia/` | data generation, preprocessing, vectors, training, evaluation |
| `02_Code_Source/fog/` | Fog services |
| `02_Code_Source/cloud/` | API, dashboard, database |
| `03_Simulation/` | Wokwi diagram, libraries and public-project link |
| `04_Donnees/` | datasets and dataset documentation |
| `05_Planification/` … `09_Materiel_reel/` | planning and later deliverables |

## Current status — 2026-12-04

| Area | Status |
|---|---|
| Edge firmware | integrated from the Wokwi prototype into `02_Code_Source/edge/` |
| Feature parity | **45/45 vectors pass [M]**: 6 base + 39 extra |
| Wokwi local run | boot, acquisition, processing, alarm and serial demo commands exercised **[I]** |
| Live MQTT | **blocked**: broker host/permissions still needed from Kaouther |
| Edge model / replay | **pending**: `model.h` (Maroua) and replay integration of `test_data.h` |
| Crack calibration | **pending contract confirmation**: currently 0–5 mm, `TODO(contract)` |

`[M]` = measured on the host, `[I]` = Wokwi/simulator value.

## Edge quick start

The detailed Edge document is:

```text
02_Code_Source/edge/README.md
```

Public Wokwi project:

```text
https://wokwi.com/projects/482210114726461441
```

Host checks, from the repository root:

```bash
python3 02_Code_Source/edge/test/feature_parity_check.py
python3 02_Code_Source/edge/test/check_vectors.py --results

python3 02_Code_Source/edge/test/check_vectors.py --results \
  --vectors 02_Code_Source/ia/data_preprocessing/test_vectors_extra.json
```

Expected:

```text
RESULT: 6/6 vectors within contract tolerance
RESULT: 39/39 vectors within contract tolerance
```

To reproduce Alae's per-vector report from the **C++** results:

```bash
python3 02_Code_Source/edge/test/check_vectors.py \
  --json-out /tmp/cpp_extra.json \
  --vectors 02_Code_Source/ia/data_preprocessing/test_vectors_extra.json

cd 02_Code_Source/ia/data_preprocessing
python check_vectors.py test_vectors_extra.json --results /tmp/cpp_extra.json
```

The Python data checker needs `numpy`; see `02_Code_Source/requirements.txt`.

## Wokwi serial demo

Serial Monitor at **115200 baud**:

| Command | Effect |
|---|---|
| `help` | print the command list |
| `shock` | inject a 0.12 g impulse into the next sample |
| `fault on` / `fault off` | force / clear an MPU fault (flag bit 1) |
| `crack fault` / `crack off` | force / clear an out-of-range crack value (flag bit 2) |

Expected evidence in the log: `[ALERT] SHOCK`, `[ALERT] SENSOR FAULT`,
`[ALARM] detection->buzzer = ... us`, and `[CHRONO]` timing lines.

## Contract essentials

- Topic prefix: `m2i2a/equipe21/<bldg>/`
- Schema: `schema: 1`
- `telemetry`: QoS 0
- `alert`: QoS 1
- `status`: QoS 1, retained
- `cmd/model`: QoS 1, retained
- Flag bits: 0 DHT error, 1 MPU error, 2 crack out-of-range, 3 outlier
  replaced, 4 time unsynchronised.
- Contract changes go through **Sabrina**; do not silently fork the values.
- No secrets in the repository. The git archive limit is **20 MB**.

## Pending handoffs

| From | Needed for |
|---|---|
| **Kaouther** | real MQTT broker host/port, ACL user and topic permissions |
| **Sabrina** | confirm 0–5 mm potentiometer calibration and `cmd/model` payload |
| **Maroua** | `model.h`, feature order, real `score` |
| **Alae** | replay-mode integration of the existing `test_data.h` |

## Working with git

Do not commit directly to `main` unless the team agrees. Use a branch and open a
pull request:

```bash
git switch -c feat/my-change
# edit
git add <files>
git commit -m "short description"
git push -u origin feat/my-change
```

Then open a PR on GitHub.
