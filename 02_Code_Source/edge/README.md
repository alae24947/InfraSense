# Edge firmware — ESP32 / FreeRTOS / Wokwi

Owner: **Yasmine Benhamou** (YAS-1 … YAS-10).
Public Wokwi project: <https://wokwi.com/projects/482210114726461441>
Board: **ESP32 DevKit C V4**, Arduino-ESP32 core 3.x, 115200 baud.

This folder contains the Edge part of InfraSense:

| File | Role |
|---|---|
| `firmware.ino` | FreeRTOS firmware: acquisition, processing, communication, DHT task, MQTT |
| `config.h` | Pins, identity, contract parameters, thresholds, broker placeholders |
| `README.md` | This document |
| `test/feature_parity_check.py` | Host test: compiles the real C++ feature block against Alae's vectors |
| `test/check_vectors.py` | Same host check with `--results`, `--vectors FILE`, and `--json-out FILE` for Alae's checker |
| `../../03_Simulation/diagram.json` | Wokwi wiring (ESP32, MPU6050, DHT22, potentiometer, buzzer) |
| `../../03_Simulation/libraries.txt` | Wokwi library list |
| `../../03_Simulation/wokwi_links.txt` | Public Wokwi link |

`02_Code_Source/contract/params.json` (Sabrina) is the source of truth for
sampling, window, feature and tolerance values. `config.h` mirrors it, and the
parity test fails if the two disagree.

---

## 1. Wiring

| Signal | ESP32 pin | Wokwi part |
|---|---|---|
| MPU6050 SDA / SCL | GPIO 21 / GPIO 22 | `wokwi-mpu6050` |
| DHT22 data | GPIO 4 | `wokwi-dht22` |
| Potentiometer (crack) | GPIO 34 (ADC) | `wokwi-potentiometer` |
| Buzzer | GPIO 25 | `wokwi-buzzer` |
| Serial monitor | TX / RX | `$serialMonitor` |

The potentiometer is converted as `0..4095 counts -> 0..5 mm`.
**TODO(contract):** Sabrina must confirm the 0–5 mm range and direction before
the final experiments. Until then this is an [I] assumption, not a measured
calibration.

---

## 2. Tasks, periods and priorities (YAS-3, E2)

| Task | Core | Priority | Stack | Period / trigger | Why |
|---|---:|---:|---:|---|---|
| `acquisitionTask` | 1 | 4 | 6144 B | hardware timer, 100 Hz (10 000 µs) | Must never wait for network or SD; highest priority. The timer ISR only notifies this task. |
| `processingTask` | 1 | 3 | 8192 B | one 256-sample window (2.56 s) | Mean removal, features, alarm. Runs below acquisition so a slow window cannot steal samples. |
| `communicationTask` | 0 | 1 | 8192 B | 20 ms loop | Wi-Fi, MQTT, JSON, reconnect, command subscription. Network jitter must not block sampling. |
| `dhtTask` | 0 | 1 | 4096 B | 2.5 s (10 s while failing) | DHT reads disable interrupts; keeping them off core 1 prevents lost 100 Hz timer ticks. |

Real-time objects:

- **Hardware timer** `sampleTimer`: 1 MHz tick, alarm every `SAMPLE_INTERVAL_US`
  (10 000 µs). ISR `onSampleTimer()` only increments a counter and calls
  `vTaskNotifyGiveFromISR()`.
- **`rawWindowQueue`** (length 2): `acquisitionTask` → `processingTask`.
  Acquisition uses `xQueueSend(..., 0)` and never blocks. If the queue is full,
  it removes the **oldest** window, keeps the newest one and increments
  `droppedRawWindows` (printed in the CHRONO line).
- **`telemetryQueue`** (length 5): `processingTask` → `communicationTask`.
- **`configMutex`**: protects the two thresholds updated by `cmd/model`.
- **`envMux`** (critical section): protects the latest valid DHT values shared
  with the DHT task.

Data flow:

```
100 Hz HW timer ISR
        | notify
        v
acquisitionTask --rawWindowQueue(2)--> processingTask --telemetryQueue(5)--> communicationTask
  read MPU + pot                       mean removal, FFT, flags               JSON, MQTT, reconnect
        ^                                                                              |
        |                                                                       Wi-Fi / broker
   dhtTask (core 0) --latest valid T/RH---------------------------------------------+
```

No `delay()` in the acquisition path. `loop()` only handles serial demo
commands and the buzzer timeout.

---

## 3. Contract mapping (section 4.2 / 4.3)

Prefix: `m2i2a/equipe21/building1/` (`BUILDING_ID` in `config.h`).

| Suffix | Direction | QoS | Retained | Payload |
|---|---|---:|---:|---|
| `telemetry` | Edge → Fog | 0 | no | sensors + features, every 4 windows |
| `alert` | Edge → Fog | 1 | no | telemetry fields + `event`, `score`, `local_alarm_ms` |
| `status` | Edge → Fog | 1 | **yes** | `online`, Last Will `offline` |
| `cmd/model` | Fog → Edge | 1 | yes (subscription) | `{"schema":1,"version":"...","params":{...}}` |

Telemetry JSON (field names fixed by the contract). `ARDUINOJSON_USE_LONG_LONG`
is enabled in `firmware.ino` so `ts_ms` is not truncated to 32 bits on ESP32:

```json
{
  "schema": 1,
  "bldg": "building1",
  "node": "node1",
  "seq": 1042,
  "ts_ms": 1790000000000,
  "t_c": 21.4,
  "rh": 55.2,
  "crack_mm": 0.35,
  "rms_g": 0.0042,
  "peak_g": 0.0210,
  "crest": 5.0,
  "f_hz": 6.84,
  "shock": 0,
  "flags": 0,
  "edge_model": "edge-0.1.0"
}
```

Alert = the same fields **plus** `event` (`shock`, `crack_jump` or
`sensor_fault`), `score` and `local_alarm_ms`.

MQTT behaviour implemented in `communicationTask` / `connectMqtt()`:

- Last Will configured **before** connecting: `status`, retained, QoS 1,
  payload `offline`.
- On connect: subscribe `cmd/model` QoS 1, publish `status=online` retained QoS 1.
- Reconnect: non-blocking Wi-Fi state machine, MQTT retry backoff 1 s → 30 s.
- `cmd/model` updates `shock_peak_threshold_g` and
  `crack_jump_threshold_mm` under `configMutex`. Other params are ignored until
  Maroua defines them.
- While offline: up to 8 **alerts** are kept (oldest dropped) and sent when the
  broker returns. Plain telemetry is dropped because QoS 0 data is stale by then.

> **Broker status:** `MQTT_HOST` is still
> `REPLACE_WITH_KAOUTHER_BROKER_HOST`. The firmware detects this and runs in
> **local-only mode** (`[MQTT] MQTT_HOST not set ... no MQTT attempts`).
> "Valid JSON reaches the broker" is therefore **not yet proven**; it needs
> Kaouther's host/ACL handoff. No credential belongs in this repository.

---

## 4. Preprocessing and error handling (YAS-4, E3)

| Case | Rule | Flag |
|---|---|---|
| DHT22 invalid / missing | keep last valid `t_c`, `rh`; 20 °C / 50 % RH before the first valid read | bit 0 latched on **any** invalid read (reported in the next window); also while no valid reading exists |
| MPU6050 missing or forced fault | keep last valid `ax` | bit 1 |
| MPU sample non-finite or `abs(ax) > 2 g` | replace with last valid sample | bit 3 (+ bit 1) |
| Crack outside 0…`CRACK_MAX_MM` | keep last valid value | bit 2 |
| Clock not synchronised (epoch < 2023-01-01) | `ts_ms` = uptime, not UTC | bit 4 |

`flags` is the OR of all samples in the window plus the environment read.

**Mean removal:** every window has its mean subtracted before features.
**Smoothing:** `contract/params.json` v2 says `"smoothing_before_features":
false`, so the feature input is deliberately **not** smoothed; this is required
for C++/Python parity. The crack channel is already smoothed by the 256-sample
window mean used for `crack_mm`. If the professor requires a separate filter,
add it **only** to the alarm/display path, never before `computeFeatures()`.
This is an [I] design decision, documented here rather than hidden in code.

Crack conversion: `crack_mm = analogRead(POT_PIN) / 4095 * CRACK_MAX_MM`,
then `crack_mm` in telemetry is the mean over the window. A sudden change
between two window means above `CRACK_JUMP_THRESHOLD_MM` raises `crack_jump`.

---

## 5. Features and parity with Alae (YAS-5)

Implemented exactly as `contract/params.json` v2 and
`02_Code_Source/ia/data_preprocessing/features.py`:

1. keep the first 256 samples;
2. subtract the window mean;
3. `rms_g = sqrt(mean(x²))`, `peak_g = max(abs(x))`, `crest = peak/rms`;
4. multiply the mean-removed window by a **symmetric Hann**
   `w[i] = 0.5 * (1 - cos(2πi/(N-1)))`, applied **only** to the FFT input;
5. take `rfft`, find the largest magnitude in the **inclusive [1, 20] Hz** band;
6. refine with a parabola through the **log** of the 3 magnitudes around the peak;
7. degenerate window (`rms < 1e-6 g`): `crest = 0`, `f_hz = 0`.

Host parity result **[M]** (measured on the host, not a Wokwi estimate),
2026-12-04:

```
$ python3 02_Code_Source/edge/test/feature_parity_check.py
RESULT: 6/6 vectors within contract tolerance

$ python3 02_Code_Source/edge/test/check_vectors.py --results
RESULT: 6/6 vectors within contract tolerance

$ python3 02_Code_Source/edge/test/check_vectors.py --results \
      --vectors 02_Code_Source/ia/data_preprocessing/test_vectors_extra.json
RESULT: 39/39 vectors within contract tolerance
```

Total: **45/45 vectors** (6 base + 39 extra) within the contract tolerance.
Worst base-vector errors: relative **1.15e-4** (contract limit 1e-3),
frequency **2.82e-7 Hz** (limit 0.01 Hz). The extra file includes degenerate
windows (`flat_0.98`, `zeros`, `flat_float_residue`); those are judged by the
same rule as Alae's checker: `crest == 0`, `f_hz == 0`, `rms < MIN_RMS_G`.
The test compiles the **same** feature block extracted from `firmware.ino`;
it is not a second implementation. It runs on the host with `g++`, so the
ESP32/Wokwi timing itself stays [I].

To reproduce Alae's own per-vector report from the C++ results:

```
# 1) C++ produces the results JSON
$ python3 02_Code_Source/edge/test/check_vectors.py --json-out /tmp/cpp_extra.json \
      --vectors 02_Code_Source/ia/data_preprocessing/test_vectors_extra.json

# 2) Alae's checker compares it, one line per vector
$ cd 02_Code_Source/ia/data_preprocessing
$ python check_vectors.py test_vectors_extra.json --results /tmp/cpp_extra.json
SUMMARY: 39 PASS, 0 INFO, 0 FAIL
```

`edge/test/check_vectors.py` compiles the same marked block, so there is still
only one C++ implementation. A vector file must provide 256-sample `window`
(or `x`) arrays. The contract `params.json` remains the parameter source.

---

## 6. Local alarm v0 (YAS-6)

Until `model.h` arrives:

- shock if `peak_g >= SHOCK_PEAK_THRESHOLD_G` (0.035 g);
- crack jump if `abs(crack_mean - previous_crack_mean) >= 0.15 mm`;
- buzzer `tone(25, 2000 Hz)` for 500 ms;
- `local_alarm_ms` is measured with `micros()` from the threshold decision to
  the buzzer call and is logged as `[ALARM] detection->buzzer = ... us`.
  It is an integer number of milliseconds and may legitimately read `0` because
  the buzzer is started immediately after the decision. On Wokwi this is
  **[I]** (simulator). `score` is a placeholder rule-based value
  (1.0 / 0.8 / 0.5) and will be replaced by Maroua's model.

---

## 7. Demo controls (YAS-10)

The existing Wokwi project uses the **Serial Monitor** (115200 baud) as the
injection control, so the wiring stays the validated one:

| Command | Effect |
|---|---|
| `shock` | adds one 0.12 g impulse to the next MPU sample |
| `fault on` | forces an MPU fault (flag bit 1) |
| `fault off` | clears the forced MPU fault |
| `crack fault` | forces an out-of-range crack value (flag bit 2) |
| `crack off` | clears the forced crack fault |
| `help` | prints the command list |

The injection is visible in the serial log (`[ALERT] SHOCK`, `[ALERT] SENSOR
FAULT`) and in the buzzer. `crack fault` demonstrates flag bit 2 without
touching the wiring. If the professor insists on a physical control, add a
pushbutton to `diagram.json` and map it to the same `forceShock` flag; do not
change the validated wiring without re-running the simulation.

---

## 8. Chronogram and timing evidence (YAS-8, E2)

The firmware prints, from the task that owns the data (so acquisition never
waits on Serial):

```
[CHRONO] ACQ  seq=... max_gap_us=... ticks=... expected=... lost=... max_sample_us=... overruns=... dropped=...
[CHRONO] PROC start=... duration=... seq=...
[CHRONO] COMM seq=... mqtt=...
[ALARM]  detection->buzzer = ... us
```

How to produce the chronogram:

1. run the Wokwi project at 115200 baud for at least 30 s;
2. copy the `[CHRONO]` lines into the table below;
3. note any non-zero `overruns`, `lost`, `dropped`, or alert-buffer messages and explain them;
4. label the table **[I]** (simulator) until measured on a real ESP32.

### Captured Wokwi run **[I]** (pasted 2026-12-04, from Serial Monitor)

- Board: ESP32 DevKit C V4 (Wokwi), Arduino-ESP32 core 3.x, Wi-Fi `Wokwi-GUEST`, MQTT local-only (`MQTT_HOST` not set), `mqtt=0`.
- Commands tested during the run: `help`, `shock`, `fault on`, `fault off`, `crack fault` (repeated), `crack off` (repeated). Behaviour matched firmware (help line, demo prints, `[ALERT] SHOCK`/`SENSOR FAULT`, `[ALARM] detection->buzzer = 1386 us` on shock).
- Observed lines (examples from that capture):
  - Normal windows: `[CHRONO] PROC duration` roughly **~61–79 ms** (e.g. 62.7–78.5 ms). One spike: **seq9 after `shock`**: `PROC duration=203630 us` (~203.6 ms, **[I]** outlier in this run).
  - `[CHRONO] ACQ`: `max_gap_us` typically **10001–10025 µs**; `ticks == expected`, `lost=0` in the shown range after boot; `max_sample_us=18175 µs`; **`overruns=1`** reported repeatedly in that capture; **`dropped=0`** on ACQ lines shown. Later lines showed `[COMM] Offline alert buffer full: oldest alert dropped` (alert buffer behaviour), which is separate from `dropped` (raw windows dropped in ACQ/queue path).
- Alarm latency (firmware): `[ALARM] detection->buzzer = 1386 us` after `shock` (detection → `activateBuzzer()`), **1386 µs [I]**.

| Quantity | Symbol | Value (from this capture) | Source |
|---|---|---:|---|
| Sampling period | `Ts` | 10 000 µs | code / contract |
| Acquisition duration (observed max) | `Ta` | **18 175 µs** (`max_sample_us`) | [I] Wokwi |
| Processing duration (`PROC duration`) | `Tp` | **~62–79 ms** typical; **203.6 ms** spike at seq9 after `shock` (outlier) | [I] Wokwi |
| Max sample gap | `Gmax` | **~10 001–10 025 µs** (`max_gap_us`) | [I] Wokwi |
| Lost timer ticks | `L` | **0** in captured range (`lost=0`) | [I] Wokwi |
| Dropped raw windows (ACQ/queue) | `D` | **0** on shown ACQ lines; note alert buffer showed “oldest alert dropped” at times (separate counter) | [I] Wokwi |
| Alarm latency (`detection→buzzer`) | `Tb` | **1 386 µs** (1.386 ms) | [I] Wokwi |

**Note (honest):** `overruns=1` appears repeatedly in this capture ([I]); this is a Wokwi/simulator timing artefact context to mention, not proof of a real ESP32 overrun. For a “clean demo” table you may add a second run with `overruns=0` if observed.

Target: `Ta << Ts`, `Tp << 2.56 s`, `Gmax ≈ Ts`, `L = 0`, `overruns = 0`,
`D = 0`.
Values in §8 are from the captured Wokwi run pasted 2026-12-04 and are labeled **[I]**; replace them only if you capture a newer run.

---

## 9. Wokwi setup

1. Open <https://wokwi.com/projects/482210114726461441> (public).
2. Files: `firmware.ino`, `config.h`, `diagram.json`, `test_vectors.json`
   (reference only), `libraries.txt`.
3. Libraries: Adafruit MPU6050, Adafruit Unified Sensor, DHT sensor library,
   ArduinoMqttClient, ArduinoJson.
4. Paste the versions from this repository, then **Start Simulation**.
5. Expected local-only boot log:
   `[MQTT] MQTT_HOST not set in config.h -> local-only mode, no MQTT attempts`.
   Type `help`, then `shock` or `fault on`.
6. After Kaouther provides the broker host, set `MQTT_HOST` (and ACL user if
   needed) in `config.h`, re-run, and verify:
   - `status` retained `online` / `offline` on disconnect;
   - `telemetry` every 4 windows at QoS 0;
   - `alert` at QoS 1 with `mosquitto_sub -q 1`;
   - `cmd/model` retained update changes the thresholds.

---

## 10. YAS checklist

| Task | Status | Evidence / caveat |
|---|---|---|
| YAS-1 Wokwi project public + diagram | **done** | link above, `03_Simulation/diagram.json` |
| YAS-2 params + hardware timer | **done** | `config.h`, 100 Hz timer ISR |
| YAS-3 three tasks + queues + mutex | **done** | table in §2 |
| YAS-4 preprocessing + sensor errors | **done** | flags table in §4; no smoothing before features by contract; crack range needs Sabrina's confirmation |
| YAS-5 feature parity | **done [M]** | 45/45 vectors (6 base + 39 extra), worst base rel 1.15e-4, worst df 2.82e-7 Hz |
| YAS-6 local alarm v0 + latency | **done [I]** | threshold buzzer; capture `[ALARM]` line |
| YAS-7 MQTT JSON/QoS/LWT/reconnect/cmd | **code done, live check blocked** | needs Kaouther's broker host; local-only mode until then |
| YAS-8 chronogram | **captured [I] (Wokwi)** | §8 filled from pasted Wokwi log; re-run for a cleaner `overruns=0` if desired |
| YAS-9 replay + model integration | **waiting** | needs Alae's `test_data.h` and Maroua's `model.h` |
| YAS-10 demo controls | **done** | serial `shock`, `fault on`, `fault off`, `crack fault`, `crack off`, `help` |

---

## 11. Known limits / next inputs

- **Broker handoff (Kaouther):** host, port, ACL user, exact topic permissions.
- **Contract confirmation (Sabrina):** 0–5 mm potentiometer calibration;
  whether `cmd/model` carries more than the two thresholds.
- **Alae:** `test_data.h` is now present in this repo; replay-mode integration
  (YAS-9) is still pending. All 45 feature vectors, including
  `test_vectors_extra.json`, pass on the host [M].
- **Maroua:** `model.h` + feature order; replace the threshold alarm and the
  placeholder `score`.
- **Fallback 50 Hz** is defined in `config.h` but not activated (contract says
  only if explicitly decided).
- `features.py` currently looks for `params.json` next to itself, while the
  contract file is in `02_Code_Source/contract/params.json`. That is an
  integration issue for Alae/Sabrina, not something the Edge should fork.
- `config.h` contains no secret; the public broker needs no password.

---

## 12. Size budget (Flash and Wokwi)

Answer to the 2026-12-03 question from Alae. These are limits, not measured
build sizes; the firmware has not been rebuilt in this container.

| Item | Limit | Where it comes from |
|---|---|---|
| Edge model | **< 100 KB Flash, < 60 KB RAM** | team guide, TinyML/quantization section (MAR-3) |
| Wokwi ESP32 flash | **4 MB default**; `flashSize` accepts 2, 4, 8, 16, 32 MB | Wokwi ESP32 docs; `diagram.json` sets no `flashSize`, so 4 MB applies |
| Repository archive | **20 MB** | team guide, git rules |

For `test_data.h`, the binding limits are the ESP32 flash partition and the
100 KB model budget, not the size of the JSON vectors: the current
`test_vectors.json` is 22 KB as JSON, or 6 KB as raw float32
(6 vectors × 256 samples × 4 bytes). No separate Wokwi per-source-file byte
cap was found in the Wokwi docs checked on 2026-12-03; do not claim one.
