# Edge node (ESP32): firmware

Simulation only (Wokwi). Version `edge-0.1.0`, Jalon 2 prototype.

## Files

| File | Role |
|---|---|
| `firmware.ino` | FreeRTOS tasks, sensors, MQTT, alarm (Arduino core 2.x or 3.x) |
| `config.h` | Pins, topics, build mode, local rules [A], injection constants [A]. Contract values [C] mirror `../contract/params.json` (D1) |
| `features_edge.h` | The 4 features (`rms_g, peak_g, crest, f_hz`), same numbers as `ia/data_preprocessing/features.py` (IT-8) |
| `edge_logic.h` | Hardware-free logic: vibration injection, error flags, alarm rules and the option B decision (`shock_decision`: rule OR model), JSON builders, `cmd/model` parser. The host test runs this exact code |
| `secrets.h.example` | Template for `MODE_LOCAL`; `secrets.h` is git-ignored |
| `platformio.ini`, `wokwi.toml`, `diagram.json` | PlatformIO build + VS Code Wokwi |
| `it8_vectors.h` | Generated (`scripts/make_it8_vectors_h.py`): on-device IT-8 |
| `test_data.h` | Data-side test header (ALA-7) for the Edge model replay (Jalon 3) |
| `model_edge.h` | Generated (`ia/quantization/export_edge_model.py`, task B2): shock classifier, compressed random forest (8 trees, depth 6). `int edge_model_predict(const float x[4])`, x = `{rms_g, peak_g, crest, f_hz}`, 0 normal / 1 shock; interface in `../contract/README.md`. Host test: `scripts/run_model_edge_host.sh`. Called by `firmware.ino` in the `proc` task after the features, on every window, and **part of the alarm decision** (option B, below) (D1: +4 404 B Flash, about 60 to 68 µs per call on Wokwi [I]); copied to `03_Simulation/` by `sync_wokwi.sh` |

`03_Simulation/` holds a copy for wokwi.com (`sketch.ino` = `firmware.ino`). Run `bash 02_Code_Source/scripts/sync_wokwi.sh` after every change; `--check` verifies the copy.

## Circuit (`diagram.json`)

| Part | ESP32 pin | Role |
|---|---|---|
| MPU6050 | SDA 21, SCL 22 | X acceleration at 100 Hz, ±2 g, raw I2C |
| DHT22 | 15 | Temperature/humidity, every 2 s |
| Potentiometer "crack" | 34 (ADC1) | Crack gauge, 0–5 mm [A provisional] |
| Potentiometer "damage" | 35 (ADC1) | **Simulation control**, not a sensor: d = 0…0.15 |
| Buzzer | 25 | Local alarm |
| Red LED + 220 Ω | 26 | Local alarm |

## Tasks (README Step 3)

| Task | Core | Prio | Trigger | Job | Stack |
|---|---|---|---|---|---|
| timer ISR | 1 | — | hardware timer 100 Hz | `vTaskNotifyGiveFromISR(acq)` only | — |
| `acq` | 1 | 4 | task notification | MPU6050 X + `s_sim(t)` → 256-sample window → `qWin`; full queue → drop oldest, `overflow++`, flag bit 3 | 4 KB |
| `proc` | 1 | 3 | `qWin` | `compute_features()`; forest `edge_model_predict()`; alarm = rule `peak_g ≥ shock_g` (0.05 g default) **OR** forest → buzzer/LED, then QoS 1 alert with `trigger`; flags; telemetry every 4 windows → `qMsg` | 6 KB |
| `comm` | 0 | 2 | `qMsg` + MQTT loop | The **only** Wi-Fi/MQTT user: telemetry QoS 0, alerts QoS 1 (PUBACK), LWT, reconnect with exponential backoff (1→30 s), `cmd/model` (applied only if newer, then `status` re-published with the new `model`), serial commands | 6 KB |
| `env` | 0 | 1 | `vTaskDelayUntil` 2 s | DHT22 + both pots → `gEnv` under `envMutex`; error flags; crack-jump rule | 3 KB |

The buzzer is switched off by a FreeRTOS software timer (`alarmOffTimer`, 3 s).

Two placement choices:
- **Real-time path on core 1, network on core 0.** The DHT22 read disables interrupts for about 5 ms. It runs on core 0, so it can't delay the 100 Hz timer ISR on core 1 (P15).
- **Local alarm before network.** `proc` turns on the buzzer before it queues the alert. The alarm works with the broker down (IT-7).

## Shock alarm: rule OR model (Jalon 3 option B)

For each window, `proc` computes the rule (`shock_rule`, `peak_g ≥ shock_g`) and the forest (`edge_model_predict`).

- **Decision.** `shock_decision` in `edge_logic.h` raises the alarm if either fires, on a valid window only: no MPU6050 I2C error and finite features.
- **What follows an alarm.** The alarm sets flag bit 4, switches on the buzzer and the LED, and sends a QoS 1 `shock` alert. The alert has `"trigger"`: `rule`, `model` or `both` (contract `alert.schema.json`). The alert keeps the 5 s cool-down.

**Why OR.** The choice was made on the validation split (`ia/training/results_edge_decision_v2.md`):

| Validation | Recall | False alarms |
|---|---|---|
| Rule only (Jalon 2) | 0.734 | 19 |
| Model only | 0.992 | 4 |
| **Rule OR model** | **0.992** | 23 |
| Rule AND model | 0.734 | 0 |

- **AND is rejected.** It would miss every shock the rule misses.
- **The rule stays,** for two reasons:
  - `cmd/model` tunes it (`shock_g`), which is the remote Edge update (F.5).
  - It catches shocks outside what the forest learned. On Wokwi, of 4 accelX slider steps (0.19 to 0.25 g peak), the forest flagged only 1 and the rule all 4 (`03_Simulation/mqtt_logs/j3_optionB_wokwi/`).

**Cost.** OR keeps the rule's false alarms. On the synthetic data, all of them are sensor-fault windows (spike faults): 19 of 2496 validation windows.

## Message flags (`flags`, contract `common.schema.json`)

| Bit | Meaning |
|---|---|
| 0 | MPU6050 I2C error (sample replaced by the last good value) |
| 1 | DHT22 error (`t_c`, `rh` = null) |
| 2 | Crack gauge out of range (ADC at a rail) |
| 3 | Acquisition overflow (missed timer ticks or dropped window) |
| 4 | Shock in this window |
| 5 | Synthetic vibration (firmware injection), always set in simulation |
| 6 | Clock not synced (`ts_ms` = uptime) |

## Vibration injection (README P13)

```
x = mpu_x + s_sim(t)
s_sim = A·√2·sin(φ(t)) + n(t),   dφ/dt = 2π f_sim
f_sim = f0 · (1 + α/100 · (T − 20)) · (1 − d)
```
- Values (`gen_config.py`, building1, all [A]): f0 = 6.84 Hz, α = −0.10 %/°C, A_rms = 0.004 g, noise 0.0028 g rms.
- T is the DHT22 slider value, d the damage pot.
- Shocks use the **real sensor path**: move the MPU6050 accelX slider during a run.

## Build and run

- **wokwi.com (public link, option A, no credentials).** Upload `03_Simulation/{sketch.ino, config.h, features_edge.h, edge_logic.h, diagram.json, libraries.txt}`, then press ▶.
- **PlatformIO.** From this folder:
  - `pio run -e public` builds the public firmware.
  - `pio run -e local` needs `cp secrets.h.example secrets.h` first.
  - `pio run -e it8` runs `python ../scripts/make_it8_vectors_h.py` first.
- **VS Code Wokwi.** Build first, then "Wokwi: Start Simulator" (`wokwi.toml`).

**Serial commands** (type in the serial monitor):

| Key | Action |
|---|---|
| `t` | Send a test alert (QoS 1) |
| `s` | Print stats: timer jitter, missed ticks, overflow, inference time, alarm latency, free stack per task, heap |
| `c` | Capture a 2 s chronogram, printed as `[TR]` lines. Save the serial text, then run `python 02_Code_Source/scripts/plot_chronogram.py serial.txt` |

Without typing: at 65 s after boot the firmware prints `[STATS]` once and captures one chronogram by itself (Wokwi's serial input did not work on 6 Dec). It also works before Wi-Fi connects: `comm` is traced while it waits.

**Expected serial output:**
```
[MODEL] edge-rf8d6-v2 inference: … us for 1000 calls, … us per call [I]      (boot, model alone: D1, about 68 us on Wokwi)
WiFi OK ip=…
MQTT connected host=broker.emqx.io id=equipe21-node1-XXXX status_ok=1 sub_ok=1
[CMD] applied edge-0.2.1 …  /  [CMD] status re-published model=edge-0.2.1 ok=1   (D9, only if a Fog sends newer parameters)
[TEL] seq=0 … f_hz=6.84… (f_sim=6.8400) T=20.0 …
[SHOCK] win=… trigger=rule|model|both peak_g=… shock_g=… rule=0|1 model=0|1 buzzer latency=… us [I]
[ALERT q1] seq=0 ok=1 rtt=… ms [I]
```

## Checks

| Check | Command | Status |
|---|---|---|
| IT-8 desktop (features) | `bash 02_Code_Source/scripts/run_it8_host.sh 0` (and `1` for clamp on) | 44 PASS + 1 INFO, 0 FAIL [M] |
| Edge logic + messages | `bash 02_Code_Source/scripts/run_edge_logic_host.sh` | 33 PASS; 10 messages pass IT-1 `--strict` [M] |
| ESP32 build | `pio run -e public` / `-e it8` (PlatformIO 6.2.0, espressif32 9.0.0, Arduino core 4.0.0, toolchain GCC 15.2) | ✅ SUCCESS [M], 4 Dec 2026: public RAM 65,212 B (19.9 %), Flash 1,061,645 B (81.0 %); it8 Flash 1,109,393 B (84.6 %). Only 4 `-Wvolatile` deprecation warnings (harmless `++` on volatile counters) |
| IT-8 on device | `pio run -e it8`, run in Wokwi, save the serial, then `python 02_Code_Source/scripts/it8_serial_check.py serial.txt` | *not run* (needs Wokwi) |
| Wokwi run, jitter 60 s, IT-5, IT-7 | README §4 Step 1a / Step 3 | *not run* (needs Wokwi in a browser) |
