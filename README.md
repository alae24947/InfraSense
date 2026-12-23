# InfraSense: AIoT Structural Health Monitoring

InfraSense monitors the structural health of buildings using an **Edge / Fog / Cloud** IoT architecture with AI at each layer. An ESP32 node measures vibration, temperature, humidity and crack opening. It extracts the structure's natural frequency on the device and raises local alarms on shocks. It sends telemetry over MQTT to a Fog service, which corrects the frequency for temperature and classifies the building as **Normal**, **Surveillance** or **Danger**.

> **Try it, no installation needed:** [public Wokwi simulation](https://wokwi.com/projects/484149298256282625). It runs the real ESP32 firmware in the browser and connects to a public MQTT broker.

---

## Table of contents

1. [Motivation](#1-motivation)
2. [Architecture](#2-architecture)
3. [Edge layer: ESP32 firmware](#3-edge-layer-esp32-firmware)
4. [MQTT communication contract](#4-mqtt-communication-contract)
5. [Fog layer](#5-fog-layer)
6. [Data and AI](#6-data-and-ai)
7. [Repository structure](#7-repository-structure)
8. [Getting started](#8-getting-started)
9. [Verification and results](#9-verification-and-results)
10. [Limitations of the simulation](#10-limitations-of-the-simulation)
11. [Roadmap](#11-roadmap)

---

## 1. Motivation

Damage in a structure (cracking, loss of stiffness) lowers its natural vibration frequency. Temperature also shifts that frequency, often more than early damage does. A useful monitoring system therefore has to:

- measure ambient vibration continuously and estimate the fundamental frequency `f_hz`;
- separate the temperature effect from real damage;
- react instantly and locally to shocks, even when the network is down;
- bring the data to a place where trends can be analysed and models retrained.

InfraSense places each of these jobs on the layer where it works best.

## 2. Architecture

```mermaid
flowchart LR
  subgraph EDGE["Edge: ESP32 (FreeRTOS)"]
    S1[MPU6050<br/>accelerometer] --> ACQ
    S2[DHT22<br/>temp / humidity] --> ENV
    S3[Crack gauge<br/>potentiometer] --> ENV
    ACQ[acq 100 Hz] -->|qWin| PROC[proc<br/>FFT features + shock rule]
    ENV[env 0.5 Hz] -.mutex.-> PROC
    PROC -->|qMsg| COMM[comm<br/>MQTT client]
    PROC --> BUZ[Buzzer + LED<br/>local alarm]
  end
  subgraph FOG["Fog: Docker on PC/VM"]
    BRK[(Mosquitto 2<br/>auth + ACL)]
    FS[Fog service<br/>validation, T-compensation,<br/>state 0/1/2]
    DB[(SQLite buffer)]
    BRK --> FS --> DB
  end
  subgraph CLOUD["Cloud (Jalon 3)"]
    API[FastAPI]
    TR[Model training<br/>+ versioning]
    DASH[Dashboard]
  end
  COMM -- "telemetry QoS 0<br/>alert QoS 1<br/>status + LWT" --> BRK
  BRK -- "cmd/model QoS 1" --> COMM
  FS -- "fog/state (retained)" --> BRK
  DB -.-> API --> DASH
  TR -. "new model / params" .-> BRK
```

| Layer | Hardware / runtime | Responsibilities | AI role |
|---|---|---|---|
| **Edge** | ESP32 (Wokwi), FreeRTOS, C++ | 100 Hz sampling, Hann window + 256-point FFT, frequency estimation, shock and crack-jump detection, local alarm, MQTT client | On-device inference: feature extraction, compressed random forest (8 trees, depth 6) combined with the threshold rule |
| **Fog** | Docker: Mosquitto 2 + Python service | Authenticated broker, message validation, temperature compensation, temporal aggregation, building state, local storage | Heavier inference: compensation model + state classification, sensor fusion |
| **Cloud** | FastAPI, database, dashboard | Long-term storage, visualisation, model training and distribution | Training, model versioning, drift monitoring |

## 3. Edge layer: ESP32 firmware

Source: [`02_Code_Source/edge/`](02_Code_Source/edge/)

### Sensors

| Sensor | Measures | Interface |
|---|---|---|
| MPU6050 | Acceleration (vibration, shocks) | I2C (raw register access) |
| DHT22 | Air temperature and relative humidity | 1-wire |
| Potentiometer (GPIO 34) | Crack opening, in mm | ADC |
| Potentiometer (GPIO 35) | *Simulation control:* damage level `d` | ADC |

### Real-time design (FreeRTOS)

A 100 Hz hardware timer ISR only notifies the acquisition task. All blocking work runs in lower-priority tasks, so slow sensor reads never delay sampling.

| Task | Priority / core | Trigger | Job |
|---|---|---|---|
| `acq` | 4 / core 1 | timer notification (10 ms) | Read accelerometer, fill 256-sample window, push to `qWin` |
| `proc` | 3 / core 1 | `qWin` | Compute features, apply shock / crack rules, drive buzzer, build JSON into `qMsg` |
| `comm` | 2 / core 0 | `qMsg` | Only MQTT user: publish, reconnect with backoff, receive `cmd/model` |
| `env` | 1 / core 0 | every 2 s | DHT22 + potentiometers into a mutex-protected struct, error flags |

Synchronisation: 2 queues (`qWin`, `qMsg`), 1 mutex (`envMutex`), 1 software timer.

### Signal processing

Each 2.56 s window (256 samples at 100 Hz) produces four features: `rms_g`, `peak_g`, `crest` and `f_hz`. The frequency comes from a symmetric Hann window, a 256-point FFT and log-parabolic peak interpolation in the 1–20 Hz band ([`features_edge.h`](02_Code_Source/edge/features_edge.h)). The C++ implementation matches the Python reference bit-for-bit within tolerance (test IT-8).

### Local alarm

A shock turns on the buzzer and red LED immediately when the threshold rule (`peak_g ≥ 0.05 g`) **or** the embedded random forest fires; a sudden crack jump does the same. A QoS 1 alert is then queued for the broker, and its `trigger` field says which detector fired (`rule`, `model` or both). The alarm does not depend on the network. Alerts that could not be sent are kept and retried.

### Build modes

- `MODE_PUBLIC`: public Wokwi project, public broker `broker.emqx.io`, no credentials in the code.
- `MODE_LOCAL`: credentials from `secrets.h` (git-ignored; template: `secrets.h.example`) for the secured Docker broker.

## 4. MQTT communication contract

Source: [`02_Code_Source/contract/`](02_Code_Source/contract/). Every message has a JSON Schema (draft 2020-12) and a valid example.

Topic prefix: `m2i2a/equipe21/<bldg>/`

| Topic | Direction | QoS | Retained | Content |
|---|---|---|---|---|
| `telemetry` | Edge → Fog | 0 | no | Features + environment, every ≈ 10.24 s |
| `alert` | Edge → Fog | 1 | no | `shock`, `crack_jump`, `test`, with `trigger` |
| `status` | Edge → all | 1 | yes | `online`; `offline` sent as Last Will |
| `cmd/model` | Fog → Edge | 1 | yes | New parameters; applied only if valid **and** newer |
| `fog/state` | Fog → Cloud | 1 | yes | 0 Normal, 1 Surveillance, 2 Danger |

Every message carries a millisecond timestamp (`ts_ms`), a sequence number and a `flags` bitfield for sensor errors and synthetic data. `validate_contract.py` checks the schemas and also the cross-field rules a schema cannot express.

## 5. Fog layer

Source: [`02_Code_Source/fog/`](02_Code_Source/fog/)

- **Broker:** Eclipse Mosquitto 2 in Docker ([`docker-compose.yml`](02_Code_Source/docker-compose.yml)), with password authentication and a least-privilege ACL. There is one account per role (`edge21`, `fog21`, `viewer21`), and each account may only publish or subscribe to its own topics.
- **Fog service** ([`fog/service/fog_service.py`](02_Code_Source/fog/service/fog_service.py)):
  1. validates every incoming message against the contract;
  2. corrects the frequency for temperature with a linear model per building fitted on the training data (building1: `f_exp = 6.9556 − 0.00631 · T`, [`compensation_v3.json`](02_Code_Source/fog/temperature_compensation/compensation_v3.json));
  3. waits for K = 12 valid telemetries (about 2 min), then decides the state with the versioned model `fog-vN` (gradient boosting on history features); the median rule is only the fallback;
  4. publishes `fog/state` (retained) with the `model_version`;
  5. stores everything in a local SQLite buffer ([`storage/store.py`](02_Code_Source/fog/storage/store.py)) and sends states and alerts to the Cloud through an outbox: nothing is lost or duplicated if the Cloud is down;
  6. checks `GET /api/modele/latest` every 60 s, reloads a new model without restarting, and forwards new Edge parameters on `cmd/model`.
- **Cloud** ([`cloud/api/main.py`](02_Code_Source/cloud/api/main.py)): FastAPI + SQLite in Docker, every route behind an `X-API-Key` header (401 otherwise). It stores measurements, alerts, states and node statuses, serves the history and the latest model (`/api/modele/latest`), and ignores resent messages.
- **Dashboard** ([`cloud/dashboard/app.py`](02_Code_Source/cloud/dashboard/app.py)): Streamlit on port 8501, with the state of each building, alerts, compensated-frequency history and the model version of each layer.

## 6. Data and AI

Sources: [`02_Code_Source/ia/`](02_Code_Source/ia/), [`04_Donnees/`](04_Donnees/)

### Dataset

- **Synthetic, physics-based dataset v2:** 14,784 samples across two buildings, generated with a fixed seed (2027) from a documented model. The fundamental frequency is 6.84 Hz, with temperature dependence, progressive damage, ambient noise, shocks and sensor faults.
- **Leakage-free split:** whole sequences are split in time order with a gap of at least 2 days. Train 9,792 / validation 2,496 / test 2,496.
- **Documentation:** schema, labelling rule, design decisions and a note on the Z24 bridge benchmark (used for the temperature method) are in [`04_Donnees/dataset_documentation/`](04_Donnees/dataset_documentation/).
- **Reproducible:** `generate_v2.py` rebuilds the CSV byte-identically. The generator stops if any consistency check fails.
- **Dataset v3 (Jalon 3):** one row = one telemetry message (10.24 s), 51,840 rows (train 34,560 / validation 8,640 / test 8,640), every row a valid contract message; `generate_v3.py` rebuilds it ([`dataset_v3.md`](04_Donnees/dataset_documentation/dataset_v3.md)).

### Models

| Layer | Model | Test result [synthetic data] |
|---|---|---|
| Edge | Random forest, 8 trees, depth 6 (276 nodes), exported to C (`edge/model_edge.h`); alarm = threshold rule **OR** forest | Forest F1 0.967; alarm recall 0.992 |
| Fog | HistGradientBoosting on 12-telemetry history features, versioned `fog-vN`, hot reload | macro-F1 0.951, Surveillance detected after 0.2 min |
| Cloud | `retrain.py` (versioning, refuses a validation F1 drop > 0.02) and `retrain_criterion.py` (drift supervision) | 8/8 "OK" without drift, each drift scenario caught |

Details: [`02_Code_Source/ia/training/`](02_Code_Source/ia/training/) (one results file per model, validation for the choice, a single test evaluation).

## 7. Repository structure

```
InfraSense/
├── 00_Equipe/              Team sheet and contributions
├── 01_Rapport/             Reports
├── 02_Code_Source/
│   ├── edge/               ESP32 firmware (FreeRTOS, C++), PlatformIO + Wokwi config
│   ├── fog/                Mosquitto config, Fog service, compensation, storage
│   ├── cloud/              FastAPI + SQLite, model registry, Streamlit dashboard
│   ├── ia/                 Dataset generation, preprocessing, training, evaluation, tests
│   ├── contract/           MQTT JSON schemas, examples, feature parameters
│   ├── scripts/            Test runners, validators, emulators, plotting tools
│   ├── docker-compose.yml
│   └── requirements.txt
├── 03_Simulation/          Wokwi project files, serial logs, broker logs, chronograms
├── 04_Donnees/             Datasets and their documentation
├── 05_Planification/       Planning (Gantt)
├── 06_Presentation/        Slides
└── 07_Video/               Demo video
```

Each folder in `02_Code_Source/` has its own README with details. Folders 00, 01 and 05–07 are filled for the final delivery. No `08_Startup/` (research pathway) and no `09_Materiel_reel/` (simulation only).

## 8. Getting started

### Prerequisites

- Python 3.13
- Docker Desktop (for the broker and the C++ host tests)
- Git Bash or WSL to run the `.sh` scripts on Windows
- Optional: PlatformIO (installed into the virtual environment by `requirements.txt`) to build the firmware locally

### 1. Python environment and offline checks

```bash
python -m venv .venv
source .venv/bin/activate            # PowerShell: .venv\Scripts\Activate.ps1
pip install -r 02_Code_Source/requirements.txt

python 02_Code_Source/ia/dataset_generation/generate_v2.py   # rebuild dataset v2
cd 02_Code_Source/ia/dataset_generation && python generate_v3.py && python generate_v3.py --spectra last && python generate_v3.py --alpha-pos && cd -   # dataset v3 (git-ignored)
bash 02_Code_Source/scripts/run_all_checks.sh                 # expected: ALL CHECKS: 17 PASS, 0 FAIL
```

### 2. Secured broker and Fog pipeline (Docker)

```bash
cd 02_Code_Source
bash scripts/make_env.sh              # generates .env and the password file (both git-ignored)
docker compose up -d mosquitto
bash scripts/test_broker_acl.sh       # authentication + ACL tests
bash scripts/test_e2e_local.sh        # emulated Edge → broker → Fog service → viewer
cd ..
bash 02_Code_Source/scripts/run_all_checks.sh --broker        # expected: 19 PASS
bash 02_Code_Source/scripts/run_all_checks.sh --docker --restart   # whole stack in Docker, expected: 24 PASS
```

### 3. Edge simulation in Wokwi

1. Open the [public Wokwi project](https://wokwi.com/projects/484149298256282625) and press ▶.
2. The serial monitor shows the boot banner, `WiFi OK`, `MQTT connected … status_ok=1 sub_ok=1`, then a `[TEL]` line about every 10 s.
3. Move the MPU6050 **accelX** slider sharply. A `[SHOCK]` line appears, the buzzer and LED turn on, and an `[ALERT q1] … ok=1` line follows.
4. Optional: watch the messages from your PC:

   ```bash
   docker run --rm eclipse-mosquitto:2 mosquitto_sub -h broker.emqx.io -t 'm2i2a/equipe21/#' -v
   ```

To build the firmware locally: `cd 02_Code_Source/edge && pio run -e public`. The Wokwi copy in `03_Simulation/` is kept in sync with `scripts/sync_wokwi.sh`.

## 9. Verification and results

`bash 02_Code_Source/scripts/run_all_checks.sh --docker --restart` runs 17 offline checks and 7 checks on the containers: **24 / 24 PASS** on the final code ([`03_Simulation/checks/summary.txt`](03_Simulation/checks/summary.txt), one log per check). Highlights:

| Check | Result |
|---|---|
| Dataset (size, schema, leakage-free split, reproducibility) | 21 / 21 |
| Contract validator (valid and broken messages, alert `trigger`) | 35 / 35 |
| C++ / Python feature parity (PC and simulated ESP32) | 14 / 14 ×2 on PC, 45 / 45 on device |
| Replay of `test_data.h`: PC = Wokwi, line by line | 60 / 60 identical |
| Broker security (anonymous, wrong password, forbidden topics) / TLS 8883 | 6 / 6, 4 / 4 |
| API key refusals (PC and container) | 32 / 32, 32 / 32 |
| Fog → Cloud outbox, Cloud stopped 2 min during a stream | 0 lost, 0 duplicate |
| End to end Docker (emulator → Mosquitto → Fog → Cloud → dashboard) | PASS |

## 10. Limitations of the simulation

- **Vibration is synthetic.** Wokwi's MPU6050 cannot produce a structural vibration signal. The firmware adds a documented physical model to the real sensor path: a temperature- and damage-dependent sine wave plus noise. Every message containing synthetic data has flag bit 5 set. Shocks use the real simulated sensor.
- **The dataset is synthetic.** It was generated with an assumed temperature slope. For masonry structures, the sign of that slope may be the opposite.
- **Timings are indicative.** Inference and latency figures come from the simulator, not real silicon.
- **Public broker.** The public demo uses a shared, unauthenticated broker. Security (authentication + ACL) is shown on the Docker broker, and every incoming message is validated.
- **Out-of-band peaks.** When the dominant peak falls outside 1–20 Hz, `f_hz` is set to 0 and flag bit 7 is raised; the Fog ignores that telemetry.
- **Real hardware.** Tracking ambient vibration on a real building needs a low-noise accelerometer (ADXL355 class) instead of the MPU6050.

## 11. Roadmap

| Milestone | Date | Status |
|---|---|---|
| Jalon 1 – project sheet, initial Gantt | 15 Nov 2026 | delivered |
| Jalon 2 – architecture, Edge/Fog prototype in simulation, dataset | 6 Dec 2026 | delivered |
| Jalon 3 – AI pipeline, MQTT end to end, Cloud API and dashboard | 23 Dec 2026 | delivered |
| Final archive – report, placement study S1–S4, Gantt, slides, video | 3 Jan 2027 | in progress |
| Defence – live demonstration | 10–14 Jan 2027 | planned |

### Security note

No credentials are committed. `.env`, the broker password file and `secrets.h` are git-ignored. Only templates (`.env.example`, `secrets.h.example`) are provided. Run `scripts/make_env.sh` to generate local credentials.
