# Jalon 3 option B on Wokwi: the Edge alarm is rule OR model (22 Dec 2026)

**What was run:** the public firmware (`02_Code_Source/edge/firmware.ino`, identical to `03_Simulation/sketch.ino`). It was built with PlatformIO 6.1.18, platform espressif32@6.9.0, `pio run -e public`, and run on the Wokwi simulator with `wokwi-cli` and a scenario file. The scenario moves the MPU6050 `accelX` control.

**Broker capture:** during each run, a capture client subscribed to `m2i2a/equipe21/#` on broker.emqx.io (option A, public broker). Its output is in `mosquitto_sub -v` format, one line per message.

**Edge threshold during the runs:** the retained `cmd/model` edge-0.2.3 from the 22 Dec manual test W4 was still on the broker, so the Edge applied it at connection. The rule threshold was therefore `shock_g` = 0.06 g, not the default 0.05 g.

Timings are those of the simulator [I]. Nothing here was measured on physical hardware.

## Files

| File | Content |
|---|---|
| `scenario_impulse_then_step.yaml` | 30 ms impulse at 0.045 g (under the rule threshold), then a 0.3 g step lasting 1 s |
| `serial_impulse_then_step.txt` | Wokwi serial monitor of that run |
| `broker_impulse_then_step.log` | Broker capture of that run |
| `scenario_step_then_small_step.yaml` | 0.3 g step lasting 1 s, then a 0.04 g step lasting 1 s |
| `serial_step_then_small_step.txt` | Wokwi serial monitor of that run |
| `broker_step_then_small_step.log` | Broker capture of that run |
| `fog_engine_on_capture.txt` | Output of the Fog engine code (`fog_engine.py`) fed with `broker_impulse_then_step.log` |

## Results

| Input on `accelX` | rule (`peak_g ≥ 0.06`) | model | Alarm (buzzer + LED) | Alert on the broker |
|---|---|---|---|---|
| 30 ms impulse, 0.045 g | 0 (peak 0.0413 g) | 1 | yes | `"trigger":"model"`, value 0.0413 < threshold 0.06, delivered QoS 1, RTT 36 ms [I] |
| 0.3 g step, 1 s (run 1) | 1 (peak 0.2504 g) | 0 | yes | `"trigger":"rule"`, delivered QoS 1, RTT 37 ms [I] |
| 0.3 g step, 1 s (run 2) | 1 (peak 0.1931 g) | 0 | yes | `"trigger":"rule"`, delivered QoS 1, RTT 42 ms [I] |
| 0.04 g step, 1 s | 0 | 0 | no | none |

### Window ready → buzzer on

The firmware measures this delay with `micros()` and prints it on the `[SHOCK]` line [I]. It took 28 to 30 ms in these three alarms. It covers mostly the feature extraction (FFT) of the window.

### Contract check (IT-1, strict)

```
python 02_Code_Source/scripts/validate_contract.py --log <broker log> --strict
```

- `broker_impulse_then_step.log`: 14 accepted, 0 rejected.
- `broker_step_then_small_step.log`: 12 accepted, 0 rejected.

### Fog check

The Fog engine code accepts the `model` and `rule` alerts and stores them with their `trigger`, with 0 rejected (`fog_engine_on_capture.txt`).

## What it shows

- **The model raises the alarm alone.** The impulse under the threshold is caught by the forest only, with the same local alarm and the same alert path as a rule alarm.
- **The rule still matters.** The forest recognises a slider step only sometimes (here 0 of 2 steps; 1 of 2 in the manual run W7 below): a step is not the impulse-on-vibration shape it learned from the synthetic data. The rule catches every one. This is the out-of-distribution case that justifies keeping the rule (OR, not model only).

## Known harmless line

`E (...) ledc: ledc_get_duty(745): LEDC is not initialized` appears once, at the first alarm. It is printed by Arduino-ESP32 2.0.x (espressif32@6.9.0) inside `tone()` on its first call. The alarm code `alarmOn()` is unchanged by option B. Earlier PlatformIO captures contained no alarm, so this line did not appear in them.

## Manual check on the public Wokwi project (W7)

The same evening, the final code was pasted into the public Wokwi project and run by hand: two shocks moved with the accelX slider gave `trigger=rule` (peak 0.2175 g) and `trigger=both` (peak 0.1856 g), both delivered QoS 1 (RTT 93 and 96 ms), buzzer latency 31.7 and 30.9 ms [I]. Log: `03_Simulation/manual_tests/W7_wokwi_optionB.txt`.
