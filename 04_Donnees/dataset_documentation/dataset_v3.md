# Dataset v3: one row = one telemetry (Jalon 3, task B1)

**Author:** Alae (data owner), 14 Dec 2026. **Generator:** `02_Code_Source/ia/dataset_generation/generate_v3.py` + `gen_config_v3.py`, seed 2027.
**Fixes README P12:** in v1/v2 one row is one 2.56 s window every **600 s**. The live Fog receives one telemetry every **10.24 s**. K = 12 therefore meant 2 h of data in training, and 2 min in the Fog. In v3, one row is one telemetry, so K, delays and history features mean the same thing in training and in the Fog.

Tags: [A] assumption, [C] contract, [S] sourced, [M-syn] measured by a script on synthetic data.

## 1. What a row is

| | v2 | v3 |
|---|---|---|
| Row | 1 window (256 samples, 2.56 s) | 1 telemetry = 4 consecutive windows (10.24 s) [C `telemetry_every_n_windows`] |
| Spacing inside a sequence | 600 000 ms | **10 240 ms** (checked on every row) |
| Sequence length | 48 rows = 8 h (crack: 120 rows = 20 h) | 180 rows = 31 min (crack: **360 rows = 61 min**, accelerated) [A] |
| Columns | 18 | **20** = the telemetry fields + the v2 labels (`seq` and `flags` added) |
| Rows | 14 784 | **51 840** (train 34 560, val 8 640, test 8 640; minimum required 1 000 per split) |

**Unchanged from v2:** the schedule (248 sequences, the same chronological blocks and gaps), the stratified fault pool, the `benign_crack` / `no_crack_gauge` variants, the 0–5 mm gauge, the labels and the seed.
**Unchanged from v1:** the window physics (damped oscillator, MPU noise, temperature, shocks) and the shared `features.py`.
A safety block in `gen_config_v3.py` stops the generator if one of these inherited values changes.

### Telemetry fields (contract `telemetry.schema.json`)

`bldg, seq, ts_ms, t_c, rh, crack_mm, rms_g, peak_g, crest, f_hz, flags` are columns.

- **`seq`** is the node's telemetry counter since 2026-01-01. It steps by 1 every 10.24 s, and `ts_ms = start + seq × 10 240 ms`.
- **Constant fields are not stored:** `schema` 1, `node` node1, `n_win` 4, `overflow` 0, and no `sim` block (a real deployment, not the Wokwi injection).
- **Every row is a valid contract message.** `generate_v3.to_telemetry(row)` rebuilds the message, and `scripts/validate_contract.py` accepts it. This is checked on 8 458 rows in the generator and 9 959 rows in the tests [M-syn].

### `flags`: what the firmware would send

The rules are those of `firmware.ino` / `edge_logic.h`, and the constants are read from `edge/config.h` at run time.

| Bit | Rule | Rows [M-syn] |
|---|---|---|
| 0 MPU error | `dropout` fault (I2C failure) [A] | 139 |
| 2 crack gauge at a rail | ADC within 4 counts of 0 or 4095 [C] | 171 (all the `crack_oor` rows) |
| 4 shock | `peak_g ≥ 0.05 g` [C] without MPU error | 2 214: 2 068 true shocks + 146 spikes. 673 weak shocks (< 0.05 g) are missed **by design**, as on the device |

`stuck`, `spike`, `drift` and `crack_stuck` set no flag. The device cannot see them, so the Fog must.

**Two gates now exist** (`dataset_io.add_flags`):
- `is_flagged` is the truth, used by protocol (a).
- `device_invalid` is what the live Fog can see from the flags, `f_hz = 0` and a missing temperature, used by protocol (b).

### Shocks and spikes go into the last window [A]

A shock lasts less than one window (τ = 0.25 s). The row's `rms_g`, `peak_g` and `crest` come from the last window (contract: "features = last window"). So a shock placed there means `shock_label` always describes the features of its own row. A shock in windows 1–3 would reach the Fog only as an `alert` message, so it is not simulated. Fault episodes cover whole telemetries.

## 2. Content of `f_hz`: the 9 Dec decision

Contract v3 proposal 4 ("average 4 spectra per telemetry") is **not recorded as decided** in the repo on 14 Dec 2026. The default therefore follows the contract in force, and both versions are generated from **the same random draws**. The two files differ only in `f_hz`, so the comparison is paired.

| File | `f_hz` | `f_hz` error vs the noise-free truth (valid rows) [M-syn] |
|---|---|---|
| `dataset_v3.csv` (default, `--spectra last`) | last window (contract v2, what `firmware.ino` sends today) | std **0.638 Hz**, 6.4 % of rows off by > 0.5 Hz |
| `dataset_v3_avg4.csv` (`--spectra avg4`) | mean of the 4 Hann magnitude spectra, then the contract peak + log-parabola | std **0.128 Hz**, 0.1 % off by > 0.5 Hz |

In avg4, `rms_g`, `peak_g` and `crest` stay those of the last window. Averaging magnitudes (not power) is [A], the same as `resolution_test.py`.

**If the team adopts the averaging:** run `generate_v3.py --spectra avg4`, set `SPECTRA_DEFAULT = "avg4"` in `gen_config_v3.py`, and the firmware must compute the same thing (IT-8 parity).

## 3. What it changes for the Fog (study re-run at 10.24 s) [M-syn]

`ia/evaluation/fog_aggregation_study.py` (DD-4 method, unchanged) was re-run on the three v3 files. The results are in `fog_aggregation_results_v3*.md`. The table shows validation figures, protocol (a).

| Dataset | Strategy | macro-F1 | H1 | Sequences with a false alarm | Delay to Surveillance |
|---|---|---|---|---|---|
| v3 (last window) | median K = 12 (current Fog) | 0.899 | 2.1 % | **34 %** | 1.0 min |
| v3 (last window) | median K = 24 | 0.907 | 0.4 % | 3 % | 2.0 min |
| v3 (last window) | **trimmed K = 24** (selected by the rule) | 0.910 | 0.4 % | 3 % | 3.2 min |
| v3_avg4 | median K = 12 | 0.933 | 0.6 % | **0 %** | 0.7 min |
| v3_avg4 | **ewma K = 12** (selected by the rule) | 0.939 | 0.4 % | 0 % | 0.5 min |

**Reading.**
- **K = 12 with single windows passes the row-level limit (H1 ≤ 5 %) but not the operator's view.** One healthy 31-min sequence in three raises at least one false alarm. v2 hid this: its 48-row sequences gave fewer chances to raise one. This input is for **D4** (Maroua + Kaouther, "recalibrer K").
- **Averaging 4 spectra is the bigger gain.** It removes the sequence false alarms at K = 12 and keeps the delay under a minute. This input is for the **contract v3 decision** (Sabrina + Yasmine).
- The "sequences with a false alarm" rate depends on sequence length, so do not compare it between v2 and v3.

## 4. Sensitivity variant α > 0 (README P23)

`dataset_v3_alpha_pos.csv` (`--alpha-pos`) has the same draws, with the temperature slopes changed from −0.10 / −0.12 to **+0.10 / +0.12 %/°C**. This is the masonry case, where the frequency rises with temperature.

| | α < 0 (v3) | α > 0 (v3_alpha_pos) |
|---|---|---|
| Fitted compensation, building1 | 6.9596 − 0.00653·T Hz | 6.6902 **+** 0.00696·T Hz |
| Median K = 12 (val): macro-F1 / H1 / sequence FA | 0.899 / 2.1 % / 34 % | 0.895 / 1.9 % / 31 % |
| Median K = 24 (val) | 0.907 / 0.4 % / 3 % | 0.910 / 0.1 % / 0 % |

**Result [M-syn].** The compensation is fitted on train data, so it follows the sign. The Fog performs the same with α > 0. The 1–2 h thermal lag reported for masonry is **not** simulated (limit below).

## 5. Checks (the generator stops if one fails) and tests

**In the generator:**
- the v2 design checks;
- one split per sequence, gaps ≥ 2 days, ≥ 1 000 rows per split, ≥ 30 rows per class in val and test;
- 10.24 s spacing, and `ts_ms` consistent with `seq`;
- `flags` equal to the firmware rules, and degenerate windows have `crest = f_hz = 0`;
- rows validated as contract telemetry messages;
- `edge/config.h` and `params.json` constants equal to the generator's.

**Temperature extrapolation [A].** v3 sequences are short, so train samples fewer night minima. Four test rows lie 0.27 °C below the train minimum. This is tolerated up to **0.5 °C**, the DHT22 accuracy [S datasheet]. The generator prints those rows; v1 and v2 stay strict.

**`ia/tests/run_data_tests.py`:** 20 tests, 7 of them for v3 (reproducibility of the 3 files, schema, telemetry validity and flags, leakage, stratification, variants, Fog study up to date). Result: **20/20 PASS** [M-syn].

## 6. Files and reproduction

| File | Git |
|---|---|
| `04_Donnees/dataset_v3_schema.json` | **committed** (regenerated by the default run; the tests check it is up to date) |
| `dataset_v3.csv`, `dataset_v3_avg4.csv`, `dataset_v3_alpha_pos.csv` + `_sequences.csv` (about 8.6 MB each) | **git-ignored**, regenerable (to keep the final ZIP under 20 MB) |

```bash
cd 02_Code_Source/ia/dataset_generation
python generate_v3.py                     # dataset_v3.csv (+ schema), about 10 s
python generate_v3.py --spectra avg4      # dataset_v3_avg4.csv
python generate_v3.py --alpha-pos         # dataset_v3_alpha_pos.csv
python ../tests/run_data_tests.py         # 20/20
```
Load with `dataset_io.load("v3")`, `"v3_avg4"` or `"v3_alpha_pos"`. The variants share the v3 schema.

## 7. Limitations specific to v3

| # | Limitation | Effect |
|---|---|---|
| L11 | Crack sequences grow from 0 to 7–12 % damage in 61 min | Much faster than real damage (weeks). Delays are in minutes of a scenario, not a prognosis |
| L12 | Sequences are 31–61 min fragments days apart | No continuous history across sequences: the Fog history is reset at each sequence in training |
| L13 | Temperature barely moves inside a sequence | The compensation is learned across sequences (seasons), as in v2 |
| L14 | No DHT22 error, no overflow, no clock loss simulated (bits 1, 3, 6 never set) | The Fog's handling of those cases is tested by `test_fog_engine.py`, not by the dataset |
| L15 | Thermal lag of masonry (1–2 h, P23) not simulated in `--alpha-pos` | The sensitivity test covers the sign, not the lag |
