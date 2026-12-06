# fog/mqtt - secured local broker and node emulator

Owner: Kaouther Maza (tasks KAO-1 and KAO-3, handoff H3).

This folder gives the team two things so nobody has to wait for the Wokwi node:

1. A **secured local Mosquitto broker** (no anonymous access, password file, ACL).
2. A **node emulator** (`node_emulator.py`): a Python script that pretends to be the ESP32 and publishes contract-valid MQTT messages in five modes.

All commands below are run from `02_Code_Source/` unless stated otherwise.

## Contents

| File | Purpose |
|---|---|
| `node_emulator.py` | Fake ESP32 node (telemetry, alerts, status with Last Will) |
| `mosquitto.conf` | Docker config: anonymous access off, password file, ACL (container paths, persistence on) |
| `mosquitto.local.conf` | Same config with relative paths, for running mosquitto without Docker |
| `aclfile` | Access rules for users `edge21` and `fog21` (contract section 4.2) |
| `create_users.sh` | Builds the `passwd` file from the values in `.env` |
| `schemas/` | DRAFT JSON schemas (telemetry, alert, status), pending adoption into `contract/` by Sabrina |
| `passwd` | Generated, hashed passwords. Ignored by Git, never commit it |

## Prerequisites

- Ubuntu with `mosquitto` and `mosquitto-clients` installed
- Python 3.11 (3.12 also works for local development; avoid 3.12-only syntax because Docker uses 3.11)
- Python packages: `paho-mqtt>=2,<3`, `python-dotenv`, `jsonschema` (pinned versions go in `requirements.txt`)

```bash
sudo apt install -y mosquitto mosquitto-clients python3-venv python3-pip
sudo systemctl stop mosquitto && sudo systemctl disable mosquitto   # avoid port 1883 clashes
python3 -m venv .venv && source .venv/bin/activate
pip install "paho-mqtt>=2,<3" python-dotenv jsonschema
```

## 1. Configure `.env`

Secrets never go in code or Git. Copy the template and generate passwords:

```bash
cp .env.example .env
sed -i "s/^MQTT_EDGE_PASSWORD=.*/MQTT_EDGE_PASSWORD=$(openssl rand -hex 12)/" .env
sed -i "s/^MQTT_FOG_PASSWORD=.*/MQTT_FOG_PASSWORD=$(openssl rand -hex 12)/" .env
git check-ignore -v .env     # must print a .gitignore rule
```

Variables used here:

| Variable | Meaning | Default in `.env.example` |
|---|---|---|
| `MQTT_HOST` | Broker host | `localhost` |
| `MQTT_PORT` | Broker port | `1883` |
| `MQTT_EDGE_USER` / `MQTT_EDGE_PASSWORD` | Credentials of the emulated node | `edge21` / `change_me` |
| `MQTT_FOG_USER` / `MQTT_FOG_PASSWORD` | Credentials of the Fog service | `fog21` / `change_me` |

## 2. Create the users and start the secured broker

```bash
chmod +x fog/mqtt/create_users.sh
fog/mqtt/create_users.sh                 # creates fog/mqtt/passwd
chmod 600 fog/mqtt/passwd fog/mqtt/aclfile

ss -ltnp | grep 1883                     # must print nothing
cd fog/mqtt
mosquitto -c mosquitto.local.conf -v
```

Run the broker from inside `fog/mqtt/`: the paths to `passwd` and `aclfile` in `mosquitto.local.conf` are relative. With Docker, `mosquitto.conf` is used instead: it reads `/mosquitto/config/passwd` and `/mosquitto/config/aclfile`, so `docker-compose.yml` must mount both files next to it (see Kenza).

Limit to mention in the report: `create_users.sh` passes the password on the command line (`mosquitto_passwd -b`), which is acceptable on a development machine only.

### Access rules (ACL)

| User | Allowed |
|---|---|
| `edge21` | write `m2i2a/equipe21/+/telemetry`, `alert`, `status`; read `m2i2a/equipe21/+/cmd/#` |
| `fog21` | read and write everything under `m2i2a/equipe21/#` |

## 3. Run the emulator

Open a watcher first (as `fog21`). `-q 1` matters: a QoS 0 subscriber would downgrade what you see.

```bash
set -a && source .env && set +a
mosquitto_sub -v -q 1 -u "$MQTT_FOG_USER" -P "$MQTT_FOG_PASSWORD" \
  -t 'm2i2a/equipe21/#' -F '%t | qos=%q retain=%r | %p'
```

Then, in another terminal (the emulator connects as `edge21` and reads `.env` itself):

```bash
python fog/mqtt/node_emulator.py --building both --mode thermal --speed 10
```

### Modes

| Mode | What it does |
|---|---|
| `normal` | Stable values around 20 C with small noise |
| `thermal` | Day-night temperature curve; frequency moves opposite to temperature (-0.012 Hz/C) |
| `shock` | Shock windows: high `rms_g` and `crest`, `shock=1`, plus an alert (`event: "shock"`, QoS 1) |
| `drift` | Frequency falls up to 10 % below the healthy value and `crack_mm` rises (use with thermal behaviour) |
| `fault` | Sensor faults: sets `flags` bits and sends an alert (`event: "sensor_fault"`, QoS 1) |

Examples:

```bash
python fog/mqtt/node_emulator.py --building building1 --mode normal
python fog/mqtt/node_emulator.py --building both --mode shock --shock-prob 1 --speed 10
python fog/mqtt/node_emulator.py --building building2 --mode drift --drift-steps 40 --speed 20
python fog/mqtt/node_emulator.py --building both --mode fault --fault-prob 0.3 --speed 10
python fog/mqtt/node_emulator.py --mode shock --count 5 --speed 1000 --dry-run   # no broker needed
```

### Options

| Option | Default | Meaning |
|---|---|---|
| `--building` | `building1` | `building1`, `building2` or `both` (one MQTT client per building) |
| `--mode` | `normal` | `normal`, `thermal`, `shock`, `drift`, `fault` |
| `--speed` | `1` | 1 = real period (10.24 s, read from `contract/params.json`); 10 = ten times faster |
| `--count` | `0` | Messages per building, 0 = run until Ctrl+C |
| `--shock-prob` | `0.25` | Probability that a message is a shock (shock mode) |
| `--fault-prob` | `0.20` | Probability that a message is a sensor fault (fault mode) |
| `--drift-steps` | `40` | Number of messages for the drift to reach its maximum |
| `--sim-step-s` | `600` | Simulated seconds per message (a full day = 144 messages) |
| `--seed` | `42` | Random seed (building 2 uses seed + 1) |
| `--host`, `--port` | from `.env` | Override the broker address |
| `--dry-run` | off | Validate and print messages without connecting |

### What it publishes (contract section 4)

| Topic suffix | QoS | Retained | Content |
|---|---|---|---|
| `telemetry` | 0 | no | Periodic summary of sensors and features |
| `alert` | 1 | no | Telemetry fields plus `event`, `score`, `local_alarm_ms` (published before the matching telemetry) |
| `status` | 1 | yes | `online` on connect; `offline` on clean exit and as the Last Will |

All topics start with `m2i2a/equipe21/<building>/`. Every message has `"schema": 1`, `ts_ms` in epoch milliseconds UTC, units in g, Hz, degrees C, %RH and mm. Every message is validated against the schemas in `schemas/` before it is sent, and a message that fails validation is never published.

`flags` bits used by the emulator: bit 0 DHT22 error (last valid temperature and humidity kept), bit 1 MPU6050 error (garbage `f_hz`), bit 2 crack value out of range or stuck at 0. Bits 3 and 4 are not set.

## 4. Tests

### Dry run of every mode (contract check, IT-1)

```bash
for m in normal thermal shock drift fault; do
  python fog/mqtt/node_emulator.py --building both --mode $m --count 50 \
    --speed 1000 --dry-run > /dev/null && echo "$m OK"
done
```

### Retained status

Run after the emulator has stopped. The last `offline` message must arrive immediately with `retain=1`:

```bash
mosquitto_sub -v -q 1 -u "$MQTT_FOG_USER" -P "$MQTT_FOG_PASSWORD" \
  -t 'm2i2a/equipe21/+/status' -C 2 -F '%t | qos=%q retain=%r | %p'
```

A live watcher shows `retain=0` because retained flags are only set for messages delivered to a subscriber that connects later. The broker does not persist to disk, so retained messages are lost when it restarts.

### Last Will

A clean exit does not trigger the Last Will (the emulator publishes `offline` itself). To trigger it, kill the process hard:

```bash
python fog/mqtt/node_emulator.py --building building1 --mode normal --speed 10 &
sleep 5; pkill -9 -f node_emulator.py
```

With a 30 s keepalive, the broker publishes `offline` after roughly 30 to 45 s.

### Security tests (evidence for KAO-6 and IT-6)

Run with the secured broker up and `.env` loaded. Each of these must fail or be dropped:

```bash
# 1. anonymous connection -> refused
mosquitto_pub -t m2i2a/equipe21/building1/telemetry -m test

# 2. wrong password -> refused
mosquitto_pub -u edge21 -P wrong -t m2i2a/equipe21/building1/telemetry -m test
MQTT_EDGE_PASSWORD=wrong python fog/mqtt/node_emulator.py --count 1

# 3. edge21 writes outside its ACL -> dropped (check the broker log and the fog21 watcher)
mosquitto_pub -u "$MQTT_EDGE_USER" -P "$MQTT_EDGE_PASSWORD" -q 1 \
  -t m2i2a/equipe21/building1/fog/state -m '{"x":1}'

# 4. edge21 subscribes to Fog topics -> receives nothing while the emulator runs
mosquitto_sub -v -u "$MQTT_EDGE_USER" -P "$MQTT_EDGE_PASSWORD" -t 'm2i2a/equipe21/#' -W 15
```

Mosquitto drops an unauthorised publish silently from the client's point of view, so the proof is the broker log plus an empty watcher. Save the outputs in `03_Simulation/mqtt_logs/` (for example `anonymous_refused.log`). A test that was not run is recorded as "not run", never as "passed".

## 5. v0 assumptions (to be replaced)

The physics values are **v0 assumptions** copied from `ia/dataset_generation/make_v0.py` and are replaced when Alae's generator v1 is frozen:

| Quantity | Value |
|---|---|
| Base frequency at 20 C | building1 6.84 Hz, building2 9.10 Hz |
| Temperature effect | -0.012 Hz per degree C |
| Temperature | 20 C mean, 8 C amplitude, noise sd 0.3; humidity 55 % minus the temperature offset, noise sd 2 |
| Frequency noise | sd 0.03 Hz |
| Healthy vibration | `rms_g` about 0.004, `crest` about 4.5, `peak_g = rms_g * crest` |
| Shock | `rms_g` 0.01 to 0.03, `crest` 7 to 12, frequency noise sd 0.3 Hz |
| Sensor fault | `crack_mm` 0.0 or 12.0, garbage `f_hz` between 1 and 20 Hz |
| Drift | Up to -10 % frequency, `crack_mm` from 0.3 toward 0.8 |

`score` and `local_alarm_ms` in alerts are **placeholders**. The real alarm time is measured on the ESP32 and labelled [I].

## 6. Open points for Sabrina (contract owner)

1. The schemas in `schemas/` are drafts. Adopt them into `contract/` or replace them.
2. The `status` payload is JSON with a `status` field (`online` or `offline`). This is a proposal, because the guide only says "online or offline".
3. Fault flag mapping: bit 2 for a stuck-at-0 or out-of-range crack value, bit 1 for an MPU6050 error, bit 0 for a DHT22 error. Please confirm.

## 7. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `Connection refused` | No broker is running on port 1883. Start it (section 2) |
| `Address already in use` | Another Mosquitto holds the port: `ss -ltnp \| grep 1883`, then stop it or `sudo systemctl stop mosquitto` |
| `MQTT_EDGE_USER / MQTT_EDGE_PASSWORD missing` | `.env` does not exist or is incomplete (section 1) |
| `could not connect (refused or timeout)` | Wrong credentials, or the `passwd` file was not regenerated after changing `.env` |
| Warning about `aclfile` permissions | `chmod 600 fog/mqtt/aclfile fog/mqtt/passwd` |
| `No such file` for `create_users.sh` | You are in the wrong folder; run it from `02_Code_Source/` |
