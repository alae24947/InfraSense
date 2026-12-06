# InfraSense: AIoT Structural Health Monitoring

**Team 21** · Master 2 I2A, Embedded Systems and IoT · Université M'Hamed Bougara de Boumerdès (UMBB) · Supervisor: Dr. Djerbi

InfraSense monitors the structural health of buildings using an **Edge / Fog / Cloud** IoT architecture with AI at each layer. An ESP32 node measures vibration, temperature, humidity and crack opening. It extracts the structure's natural frequency on the device and raises local alarms on shocks. It sends telemetry over MQTT to a Fog service, which corrects the frequency for temperature and classifies the building as **Normal**, **Surveillance** or **Danger**.

> **Try it, no installation needed:** [public Wokwi simulation](https://wokwi.com/projects/482507623176732673). It runs the real ESP32 firmware in the browser and connects to a public MQTT broker.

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
| **Edge** | ESP32 (Wokwi), FreeRTOS, C++ | 100 Hz sampling, Hann window + 256-point FFT, frequency estimation, shock and crack-jump detection, local alarm, MQTT client | Lightweight on-device inference (feature extraction + detection rules; int8 TinyML model is the target) |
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

A shock (`peak_g ≥ 0.05 g`) or a sudden crack jump turns on the buzzer and red LED immediately. A QoS 1 alert is then queued for the broker. The alarm does not depend on the network. Alerts that could not be sent are kept and retried.

### Build modes

- `MODE_PUBLIC`: public Wokwi project, public broker `broker.emqx.io`, no credentials in the code.
- `MODE_LOCAL`: credentials from `secrets.h` (git-ignored; template: `secrets.h.example`) for the secured Docker broker.

## 4. MQTT communication contract

Source: [`02_Code_Source/contract/`](02_Code_Source/contract/). Every message has a JSON Schema (draft 2020-12) and a valid example.

Topic prefix: `m2i2a/equipe21/<bldg>/`

| Topic | Direction | QoS | Retained | Content |
|---|---|---|---|---|
| `telemetry` | Edge → Fog | 0 | no | Features + environment, every ≈ 10.24 s |
| `alert` | Edge → Fog | 1 | no | `shock`, `crack_jump`, `test` |
| `status` | Edge → all | 1 | yes | `online`; `offline` sent as Last Will |
| `cmd/model` | Fog → Edge | 1 | yes | New parameters; applied only if valid **and** newer |
| `fog/state` | Fog → Cloud | 1 | yes | 0 Normal, 1 Surveillance, 2 Danger |

Every message carries a millisecond timestamp (`ts_ms`), a sequence number and a `flags` bitfield for sensor errors and synthetic data. `validate_contract.py` checks the schemas and also the cross-field rules a schema cannot express.

## 5. Fog layer

Source: [`02_Code_Source/fog/`](02_Code_Source/fog/)

- **Broker:** Eclipse Mosquitto 2 in Docker ([`docker-compose.yml`](02_Code_Source/docker-compose.yml)), with password authentication and a least-privilege ACL. There is one account per role (`edge21`, `fog21`, `viewer21`), and each account may only publish or subscribe to its own topics.
- **Fog service** ([`fog/service/fog_service.py`](02_Code_Source/fog/service/fog_service.py)):
  1. validates every incoming message against the contract;
  2. corrects the frequency for temperature with a linear model fitted on the training data, `f_exp = 6.9755 − 0.007465 · T` ([`temperature_compensation/`](02_Code_Source/fog/temperature_compensation/));
  3. aggregates the median of the last K = 12 windows;
  4. classifies the building state and publishes `fog/state` (retained);
  5. stores everything in a local SQLite buffer ([`storage/store.py`](02_Code_Source/fog/storage/store.py)).

## 6. Data and AI

Sources: [`02_Code_Source/ia/`](02_Code_Source/ia/), [`04_Donnees/`](04_Donnees/)

### Dataset

- **Synthetic, physics-based dataset v2:** 14,784 samples across two buildings, generated with a fixed seed (2027) from a documented model. The fundamental frequency is 6.84 Hz, with temperature dependence, progressive damage, ambient noise, shocks and sensor faults.
- **Leakage-free split:** whole sequences are split in time order with a gap of at least 2 days. Train 9,792 / validation 2,496 / test 2,496.
- **Documentation:** schema, labelling rule, design decisions and a note on the Z24 bridge benchmark (used for the temperature method) are in [`04_Donnees/dataset_documentation/`](04_Donnees/dataset_documentation/).
- **Reproducible:** `generate_v2.py` rebuilds the CSV byte-identically. The generator stops if any consistency check fails.

### Models (work in progress)

[`ia/training/train_edge_v2.py`](02_Code_Source/ia/training/train_edge_v2.py) compares a reference rule, logistic regression and random forest on the four Edge features. Validation-set F1 scores (the test set is reserved for a single final evaluation):

| Detector | Reference rule | Logistic regression | Random forest |
|---|---|---|---|
| Shock | 0.78 | 0.94 | 0.98 |
| Sensor fault | 0.57 | 0.59 | — |

Next steps: the Fog state model, final test scores, and int8 quantisation for deployment on the ESP32.

## 7. Repository structure

```
InfraSense/
├── 00_Equipe/              Team information
├── 01_Rapport/             Report
├── 02_Code_Source/
│   ├── edge/               ESP32 firmware (FreeRTOS, C++), PlatformIO + Wokwi config
│   ├── fog/                Mosquitto config, Fog service, compensation, storage
│   ├── cloud/              API, database, dashboard (planned)
│   ├── ia/                 Dataset generation, preprocessing, training, evaluation, tests
│   ├── contract/           MQTT JSON schemas, examples, feature parameters
│   ├── scripts/            Test runners, validators, emulators, plotting tools
│   ├── docker-compose.yml
│   └── requirements.txt
├── 03_Simulation/          Wokwi project files, serial logs, broker logs, chronograms
├── 04_Donnees/             Datasets and their documentation
├── 05_Planification/       Planning (Gantt)
├── 06_Presentation/        Slides
├── 07_Video/               Demo
├── 08_Startup/             Not applicable (research pathway)
└── 09_Materiel_reel/       Path to real hardware
```

Each folder in `02_Code_Source/` has its own README with details. Folders 00, 01 and 05–09 are filled as the project moves forward through its milestones.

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
bash 02_Code_Source/scripts/run_all_checks.sh                 # expected: ALL CHECKS: 7 PASS, 0 FAIL
```

### 2. Secured broker and Fog pipeline (Docker)

```bash
cd 02_Code_Source
bash scripts/make_env.sh              # generates .env and the password file (both git-ignored)
docker compose up -d mosquitto
bash scripts/test_broker_acl.sh       # authentication + ACL tests
bash scripts/test_e2e_local.sh        # emulated Edge → broker → Fog service → viewer
cd ..
bash 02_Code_Source/scripts/run_all_checks.sh --broker        # expected: 9 PASS
```

### 3. Edge simulation in Wokwi

1. Open the [public Wokwi project](https://wokwi.com/projects/482507623176732673) and press ▶.
2. The serial monitor shows the boot banner, `WiFi OK`, `MQTT connected … status_ok=1 sub_ok=1`, then a `[TEL]` line about every 10 s.
3. Move the MPU6050 **accelX** slider sharply. A `[SHOCK]` line appears, the buzzer and LED turn on, and an `[ALERT q1] … ok=1` line follows.
4. Optional: watch the messages from your PC:

   ```bash
   docker run --rm eclipse-mosquitto:2 mosquitto_sub -h broker.emqx.io -t 'm2i2a/equipe21/#' -v
   ```

To build the firmware locally: `cd 02_Code_Source/edge && pio run -e public`. The Wokwi copy in `03_Simulation/` is kept in sync with `scripts/sync_wokwi.sh`.

## 9. Verification and results

All results below were measured on 6 December 2026. Timings marked *[I]* come from the simulator clock and are indicative only.

| Test | What it proves | Result |
|---|---|---|
| Data tests | Dataset size, schema, leakage-free split, reproducibility | 13 / 13 PASS |
| IT-1 contract | Schemas accept valid messages and reject 20 broken ones | 28 / 28 PASS |
| IT-1 on real capture | Wokwi messages on the public broker match the contract | 55 accepted, 1 known edge case (see §10) |
| IT-5 MQTT | Telemetry, QoS 1 alert, Last Will, `cmd/model` downlink | PASS |
| IT-6 broker security | Anonymous, wrong-password and forbidden-topic attempts are refused | 6 / 6 PASS |
| IT-7 network cut | Local alarm still fires with the broker unreachable | PASS (buzzer in 22 ms [I]) |
| IT-8 C++ vs Python | Firmware features match the Python reference (desktop and on device) | 44 PASS + 1 informational, 0 FAIL |
| Edge logic host test | Flags, rules, JSON builders, command parser | 33 / 33 PASS |
| Fog engine / end-to-end | Normal → Surveillance → Danger through the real broker | 10 / 10, 7 / 7 PASS |
| ESP32 build | Firmware compiles | RAM 19.9 %, Flash 81.0 % |

**Real-time behaviour (Wokwi, [I]):**
- The acquisition period was 10.0005 ms (standard deviation 6 µs), with 0 missed ticks and 0 queue overflows over 72 s.
- Feature extraction takes 20.1 ms per window on average.
- From shock detection to buzzer takes 20 to 23 ms.

A 2-second chronogram of all four tasks is in [`03_Simulation/chronogram/`](03_Simulation/chronogram/). The serial and broker logs used as evidence are in [`03_Simulation/`](03_Simulation/).

## 10. Limitations of the simulation

- **Vibration is synthetic.** Wokwi's MPU6050 cannot produce a structural vibration signal. The firmware adds a documented physical model to the real sensor path: a temperature- and damage-dependent sine wave plus noise. Every message containing synthetic data has flag bit 5 set. Shocks use the real simulated sensor.
- **The dataset is synthetic.** It was generated with an assumed temperature slope. For masonry structures, the sign of that slope may be the opposite.
- **Timings are indicative.** Inference and latency figures come from the simulator, not real silicon.
- **Public broker.** The public demo uses a shared, unauthenticated broker. Security (authentication + ACL) is shown on the Docker broker, and every incoming message is validated.
- **Known edge case.** At the edges of the 1–20 Hz band, the frequency estimator can fall slightly outside the band during a shock. A clamp has been implemented and tested, and is pending approval in the contract.
- **Real hardware.** Tracking ambient vibration on a real building needs a low-noise accelerometer (ADXL355 class) instead of the MPU6050.

## 11. Roadmap

| Milestone | Date | Content |
|---|---|---|
| Jalon 2 | 6 Dec 2026 | Architecture, Edge/Fog prototype in simulation, dataset ✅ |
| Jalon 3 | 20 Dec 2026 | Complete AI pipeline, operational MQTT end to end, Cloud API |
| Final delivery | 3 Jan 2027 | Full project archive |
| Defence | 10–14 Jan 2027 | Live demonstration |

Planned work:
- Fog state model and final test evaluation
- int8-quantised Edge model running in the `proc` task
- FastAPI Cloud with a database and dashboard
- Over-the-air parameter updates through `cmd/model`

---

### Security note

No credentials are committed. `.env`, the broker password file and `secrets.h` are git-ignored. Only templates (`.env.example`, `secrets.h.example`) are provided. Run `scripts/make_env.sh` to generate local credentials.
