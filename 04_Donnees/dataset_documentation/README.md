# InfraSense dataset documentation (ALA-8)

**Evaluation dataset:** `04_Donnees/dataset_v2.csv` (+ `dataset_v2_sequences.csv`), decision DD-7.
**Jalon 3 (B1, 14 Dec 2026):** `dataset_v3.csv`: one row = one telemetry (10.24 s), for the Fog model (D3) and the live cadence (P12). See [dataset_v3.md](dataset_v3.md); variants `dataset_v3_avg4.csv` (4-spectra average) and `dataset_v3_alpha_pos.csv` (α > 0, P23). v2 stays the Edge evaluation dataset.
**Frozen, kept for comparison:** `dataset_v1.csv` (byte-reproducible) and `dataset_v0.csv` (not for evaluation, see [dataset_v0_README.md](dataset_v0_README.md)).
**Owner:** data role, Team 21. **Version of this document:** 2.0, 4 December 2026.
**Companion files:**
- [label_rule.md](label_rule.md): labels and evaluation protocol;
- [decisions.md](decisions.md): decision record DD-1 to DD-9, options compared;
- [z24_note.md](z24_note.md): Z24 benchmark, sources for the temperature model, limits;
- [fog_aggregation_results_v2.md](fog_aggregation_results_v2.md): generated study results;
- `../dataset_v2_schema.json` / `../dataset_v1_schema.json`: machine-readable column lists;
- `02_Code_Source/contract/params.json`: the feature contract.

**Load the data with** `02_Code_Source/ia/data_preprocessing/dataset_io.py` (`dio.load("v2")`), never with a bare `read_csv`. It validates the file against its schema and selects model inputs by name.

**Tags:**
- **[C]** contract value (`params.json`);
- **[A]** assumption, no source;
- **[S]** sourced (citation next to it);
- **[M]** measured by a script on these files;
- **[M-syn]** measured on synthetic data, not on a real building.

**Sourcing status:** the temperature model is now **consistent with sourced values for concrete** ([z24_note.md](z24_note.md)). No source was found for masonry, so every parameter is still [A] for our buildings. Never present a value as a masonry literature value.

---

## 1. Summary

| Item | v2 (evaluation) | v1 (frozen) |
|---|---|---|
| Nature | **Synthetic**: simulated ambient vibration, temperature and crack gauge of 2 masonry-like buildings | same |
| Rows × columns | 14,784 × 18, 2.30 MB [M] | 13,824 × 18, 2.14 MB |
| Sequences (train / val / test) | 248 (168 / 40 / 40) | 240 (168 / 36 / 36) |
| One row | One raw 256-sample X-axis window (2.56 s at 100 Hz [C]) through the shared `features.py`; rows 10 min apart [A] | same |
| Time span | 365 days per building from 2026-01-01 UTC; blocks train 70 % / val 15 % / test 15 % | same |
| Design | **Stratified**: every fault type and every decoupled scenario in every split (DD-1) | Random draws; gaps in val/test |
| Crack gauge range | 0 to 5 mm, **provisional** (DD-3) | 0 to 12 mm (v0 heritage) |
| Generator | `generate_v2.py` + `gen_config_v2.py` (imports v1 physics unchanged) | `generate_v1.py` + `gen_config.py` |
| Reproducibility | Seed 2027, one command, identical bytes on every run; checked by the test suite [M] | same |

## 2. Variable dictionary (v2; v1 identical except ranges)

Ranges are observed on v2 [M], not physical limits. Roles: **input** = default model input; **forbidden** = never a model input; **label**; **id**.

| # | Column | Type | Unit | Observed range / values | Role | Meaning |
|---|---|---|---|---|---|---|
| 1 | `seq_id` | int | – | 1 to 248 | id | Sequence id. A sequence is never split. |
| 2 | `bldg` | str | – | `building1`, `building2` | id (forbidden) | Simulated building |
| 3 | `ts_ms` | int | ms since epoch, UTC | 2026-01-01 to 2026-12-30 | id (forbidden) | Window timestamp |
| 4 | `t_c` | float | °C | 8.18 to 31.59 | **input** | Temperature |
| 5 | `rh` | float | % | 38.9 to 70.2 | forbidden | Relative humidity, `55 − (t_c − 20)` + noise [A] |
| 6 | `crack_mm` | float | mm | 0 to 5 (≤ 1.00 outside faults) | **input** | Crack gauge reading (section 5) |
| 7 | `rms_g` | float | g | 0 to 0.195 | **input** (Edge 1) | RMS of the mean-removed window |
| 8 | `peak_g` | float | g | 0 to 1.986 | **input** (Edge 2) | Max \|x\| of the mean-removed window |
| 9 | `crest` | float | – | 0 to 15.96 | **input** (Edge 3) | `peak_g / rms_g`; 0 if `rms_g < 1e-6` [C] |
| 10 | `f_hz` | float | Hz | 0 to 20.07 | **input** (Edge 4) | Dominant frequency: Hann + log-parabola, bins 3 to 51 [C]. Slightly above 20 Hz only on 2 spike-fault rows, because the contract does not clamp the parabola. |
| 11 | `f_healthy_hz` | float | Hz | 6.772 to 9.229 | forbidden (answer key) | Noise-free healthy frequency at `t_c` |
| 12 | `regime` | str | – | `healthy`, `shock`, `sensor_fault`, `crack_progression` | label (sequence) | Scenario of the whole sequence, not a row label |
| 13 | `fault_type` | str | – | `none`, `stuck`, `dropout`, `spike`, `drift`, `crack_oor`, `crack_stuck` | label | Injected sensor fault on this row |
| 14 | `fault_sensor` | str | – | `none`, `mpu6050`, `crack` | label | Sensor affected |
| 15 | `shock_label` | int | – | 0, 1 | label | 1 iff a shock was injected |
| 16 | `state_label` | int | – | 0, 1, 2 | label | Structural state from `d_true` ([label_rule.md](label_rule.md)) |
| 17 | `split` | str | – | `train`, `val`, `test` | split | Chronological block |
| 18 | `d_true` | float | fraction | 0 to 0.120 | forbidden (answer key) | Noise-free damage fraction |

**Sequence file `dataset_v2_sequences.csv`** (evaluation only, never an input), one row per sequence:
- `seq_id, bldg, split, regime`;
- `variant` (`none`, `benign_crack`, `no_crack_gauge`);
- `dmax`, `benign_mm`, `n_rows`, `ts_start_ms`, `ts_end_ms`;
- `fault_episodes` (`type@first-last;…`, row indexes inside the sequence).

**Column order:** The project lead's 17 contract columns plus `d_true` last; the generators stop if it changes. **Feature order** `rms_g, peak_g, crest, f_hz` is fixed by the contract (D2).
**Value names:** the v0/v1 vocabulary is kept (DD-2). The schema `values` lists are the single source of truth, and `dataset_io.load()` rejects any other value. The project lead's confirmation is pending.

## 3. Generation method (in words)

1. **Timeline.** Each building has one 365-day timeline cut in time order into train | 3-day gap | val | 3-day gap | test. Each block holds **fixed** numbers of sequences per type and per variant, shuffled inside the block.
   - v2 per building: train 48 healthy, 12 shock, 12 fault, 12 crack; val and test 10, 3, 3, 4.
2. **Sequence length.** 48 rows (8 h) for healthy, shock and fault sequences; 120 rows (20 h) for crack sequences. Rows are 10 min apart.
3. **Temperature.** Annual cycle (19.5 ± 6 °C) + daily cycle (± 2.5 °C) + per-sequence offset (σ 1 °C) + noise (σ 0.3 °C), Algiers-like [A].
4. **Healthy frequency.** `f_healthy(T) = f0·(1 + slope/100·(T − 20))`: building1 6.84 Hz and −0.10 %/°C; building2 9.10 Hz and −0.12 %/°C [A].
5. **Damage.** In crack sequences `d = dmax·(i/(n−1))^1.5`, `dmax` 7 to 12 %. The structural frequency is `f_healthy(T)·(1 − d)`.
6. **Raw window.** Damped oscillator (AR(2), ζ = 1.5 %) at that frequency, about 4 mg rms (log-σ 0.25), plus MPU6050-level noise (2.8 mg rms) [A]. 5 % of windows get 3× noise (wind, traffic, door) and keep their label.
7. **Shocks.** 35 % of rows in shock sequences and 3 % in crack sequences get a damped sinusoid at the structural frequency, 0.03 to 0.30 g. Half are weak (0.03 to 0.08 g), around the 0.05 g Edge rule [A].
8. **Sensor faults (v2).** 3 non-overlapping episodes of 5 to 12 rows per fault sequence. Their types come from a pool that is balanced within each split:
   - MPU6050: `stuck` (constant 0.98 g), `dropout` (zeros), `spike` (1 to 3 samples of 1 to 2 g);
   - gauge: `drift` (+0.15 mm per row, in range), `crack_oor` (rail 0 or 5 mm), `crack_stuck` (frozen at the last valid reading).

   Most faults stay in range, so a bound on `crack_mm` cannot detect them.
9. **Decoupled gauge scenarios (v2).**
   - `no_crack_gauge`: 25 % of crack sequences; damage without gauge opening.
   - `benign_crack`: 20 % of healthy sequences; a 0.35 to 0.60 mm opening ramp with `d = 0`.

   Both appear in every split, for both buildings.
10. **Features.** Every window goes through the repo `features.py`, after a 25-window parity check against `features_reference.py` [C].
11. **Labels** come from the injected `d`, shocks and faults ([label_rule.md](label_rule.md)).

## 4. Parameter register

| Parameter | Value | Tag | Source / next action |
|---|---|---|---|
| Sampling rate, window | 100 Hz, 256 samples, no overlap | [C] | `params.json` |
| Hann, band, refinement, degenerate rule, tolerances | symmetric Hann, 1 to 20 Hz, log-parabola, `rms < 1e-6`, 1e-3 rel / 0.01 Hz | [C] | `params.json` |
| f0 building1 / building2 | 6.84 / 9.10 Hz | [A] | Inside the 2 to 15 Hz scope of Jalon 1; no source |
| Temperature slope | −0.10 / −0.12 %/°C, linear | [A], consistent with [S] for concrete | Concrete: −0.11 to −0.15 %/°C (Xia et al. 2012); linear above 0 °C as on Z24 (Peeters & De Roeck 2001). No masonry source. Results insensitive to the slope (DD-8, [z24_note.md](z24_note.md)) |
| Temperature model | 19.5 ± 6 (season), ± 2.5 (day), offset σ 1.0, noise σ 0.3 °C | [A] | Algiers climate source to cite |
| Humidity | `55 − (t_c − 20)` + N(0, 2) % | [A] | Not an input |
| Damping ζ | 1.5 % | [A] | Masonry ambient-vibration source to cite |
| Signal rms | 4 mg, log-σ 0.25 | [A] | Inherited from the test vectors |
| MPU6050 noise | 2.8 mg rms (≈ 400 µg/√Hz × √50 Hz) | [A] | Verify on the datasheet |
| Disturbance | 5 % of windows, 3× noise | [A] | None |
| Damage thresholds | 2 %, 6 % | [A] | [label_rule.md](label_rule.md); tune on val only |
| Crack damage | `dmax` 7 to 12 %, shape 1.5, 20 h | [A] | Accelerated: real cracking takes months |
| Shocks | 35 % / 3 % of rows; 0.03 to 0.30 g; τ 0.25 s | [A] | None |
| Faults (v2) | 3 episodes × 5 to 12 rows per fault sequence; balanced type pool per split | [A] | DD-1 |
| `crack_mm` | base N(0.30, 0.06) + 5 mm·d + 0.005 mm/°C·(T − 20) + random walk (σ 0.002) + noise (σ 0.03) | [A] | v0 heritage, unsourced |
| Decoupled scenarios (v2) | `no_crack_gauge` 25 % of crack sequences; `benign_crack` 20 % of healthy sequences, 0.35 to 0.60 mm | [A] | DD-1 |
| Crack gauge range | v2: 0 to 5 mm; v1: 0 to 12 mm | [A] | **Provisional**, DD-3 (firmware mapping reported, not in the repo) |
| Row spacing | 10 min | [A] | Documented subsampling |
| Split gap | 3 days laid out, ≥ 2 days checked | [A] | Thermal-inertia argument |

## 5. How `crack_mm` relates to damage

`crack_mm ≈ base + 5 mm × d` in normal crack sequences. It is informative about the label **by construction**, not by verified physics. v2 adds sequences where that link breaks, in every split.

| [M], rows without a fault | v1 | v2 |
|---|---|---|
| Correlation `crack_mm` vs `d_true` | 0.76 | 0.58 (0.87 on non-variant sequences) |
| Mean `crack_mm` in state 0 / 1 / 2 | 0.31 / 0.47 / 0.66 mm | 0.33 / 0.45 / 0.59 mm |
| Damage without gauge opening | 2 sequences, train only | 10 (train 6, val 2, test 2) |
| Gauge opening without damage | 8 weak thermal-only sequences (7 train, 1 test) | 28 `benign_crack` (train 20, val 4, test 4), 0.41 mm mean opening |

A crack-only rule tuned on train and tested on v2 test rows [M-syn]:

| Subset | Result |
|---|---|
| Normal sequences | 14.5 % false alarms, 93 % recall |
| `benign_crack` | 67 % false alarms |
| `no_crack_gauge` | 49 % recall |

**Every Fog model must be reported with and without `crack_mm`, and on these two subsets** ([label_rule.md](label_rule.md) §4.8).

## 6. Split method and automatic checks

Split **by whole sequence, in time order, per building**, never at random. The generator stops if any check fails.

**v1 checks, also applied to v2:**
1. No `seq_id` in two splits.
2. Gap between consecutive splits ≥ 2 days, per building.
3. Both buildings in every split.
4. Val and test: ≥ 3 crack sequences and ≥ 30 rows each of state 1, state 2, shock and fault.
5. Val and test temperatures inside the train range (no extrapolation).
6. Output columns equal the 18-column contract list in order; feature order; no forbidden model input; `fault_type`/`fault_sensor` consistent; `state_label` equals the rule on `d_true`.

**Added in v2:**
7. Every fault type in val and test with ≥ 15 rows and ≥ 3 episodes.
8. Both decoupled variants in every split for both buildings.
9. `benign_crack` sequences have `d = 0`; `no_crack_gauge` sequences have `d > 0`.
10. `crack_mm` stays inside the gauge range.
11. The sequence file agrees with the dataset (ids, splits, regimes, row counts, fault episodes row by row).

Outside the generator, `dataset_io.load()` re-validates any file, and `dataset_io.xy()` refuses forbidden inputs. Rules no code can enforce: scalers and compensation fitted on train only, tuning on validation only, test used once.

## 7. Class counts per split [M]

| v2 | Rows | Seq. | state 0 | state 1 | state 2 | shock rows | fault rows | t_c (°C) |
|---|---|---|---|---|---|---|---|---|
| train | 9,792 | 168 | 7,921 | 1,080 | 791 | 460 | 599 | 8.2 to 31.6 |
| val | 2,496 | 40 | 1,903 | 393 | 200 | 128 | 157 | 14.2 to 26.6 |
| test | 2,496 | 40 | 1,883 | 373 | 240 | 118 | 148 | 9.5 to 20.6 |

Fault rows by type (v2; v1 in brackets):

| Split | stuck | dropout | spike | drift | crack_oor | crack_stuck |
|---|---|---|---|---|---|---|
| train | 85 (53) | 87 (61) | 109 (92) | 93 (71) | 111 (74) | 114 (57) |
| val | 27 (4) | 29 (40) | 19 (14) | 29 (22) | 33 (10) | 20 (11) |
| test | 23 (25) | 23 (**0**) | 18 (18) | 29 (16) | 27 (26) | 28 (40) |

Episodes per fault type: train 12, val 3, test 3, for every type. Other facts [M], v2:
- no row is both shock and fault;
- 84 shock rows lie in state 1 or 2;
- 274 `stuck`/`dropout` rows are degenerate (`crest = 0`, `f_hz = 0`);
- state 0 is 75 % of test rows (v1: 86 %), so report per-class F1, not accuracy.

## 8. Why the Fog aggregates, and with what [M-syn]

**Physics (`resolution_test.py`, drop 0.15 Hz at 6.84 Hz, ζ 1.5 %).** One window detects 71 % with 32 % false alarms. A median over 12 single windows detects 94 % with 10 %; over 36 windows, 100 % with 0 %. Averaging 4 spectra per telemetry (params v3) reaches 98 % / 4 % with 6 telemetries.

**On the dataset (`fog_aggregation_study.py`, DD-4).** 26 strategies, compensation fitted on train, selection on validation by a rule fixed in advance. **Median of the last 12 valid windows** is selected on both v2 and v1. On v2 test it scores macro-F1 0.898, H1 2.4 %, no healthy sequence with a false alarm, and a median delay of 20 min (dataset time) to Surveillance.
- K ≤ 6: about 25 % of healthy sequences raise a false alarm.
- K ≥ 18: Danger recall drops and the delay doubles.

Full tables: [fog_aggregation_results_v2.md](fog_aggregation_results_v2.md).

## 9. Limitations ("Limites de la simulation", cahier F.8)

| # | Limitation | Effect | Status |
|---|---|---|---|
| L1 | Synthetic data; physical parameters are [A] for masonry | Scores do not transfer to a real building | State it with every result. Z24 (a **concrete bridge**) sources only the temperature method; Z24 data cannot be redistributed ([z24_note.md](z24_note.md)) |
| L2 | Two buildings with fixed f0 | A model can memorise each building's frequency | `bldg` forbidden as an input; report per building |
| L3 | Crack sequences accelerated (20 h) and independent | Not the same wall degrading over months | Documented as a scenario, not a prognosis |
| L4 | `crack_mm` encodes `d` by construction | Scores with `crack_mm` are optimistic | **Mitigated in v2**: decoupled subsets in every split (section 5); D8 ablation required |
| L5 | Fault types unevenly drawn in v1 (test without `dropout`) | No per-type evaluation on v1 | **Fixed in v2** (balanced pool, DD-1) |
| L6 | One row = one single window every 10 min | The 4-spectra averaging of params v3 cannot be evaluated from rows | **Fixed in v3** (14 Dec 2026): one row per telemetry, `dataset_v3_avg4.csv` holds the averaged `f_hz` ([dataset_v3.md](dataset_v3.md)) |
| L7 | Test is the coolest block (v2: 9.5 to 20.6 °C) | Inside the train range, but not the whole range | Accepted; report the compensation error separately |
| L8 | Crack gauge range unknown (5 mm firmware, reported, vs 12 mm v0) | Only the `crack_oor` rails and the `drift` clipping depend on it | Provisional 5 mm in v2, DD-3 |
| L9 | Labels are thresholds on a simulated `d` (2 %, 6 % [A]) | Class boundaries are a design choice | [label_rule.md](label_rule.md); tune on val only |
| L10 | Small val/test (8 crack sequences each) | Rates move by several points between seeds | Report counts with every rate; check conclusions on v1 and v2 (done for DD-4) |

## 10. Reproduce and verify

From `02_Code_Source/ia/dataset_generation/` (Python 3.13; numpy, scipy, pandas):

```bash
python generate_v2.py            # v2 + sequences, all v1 and v2 checks
python generate_v1.py            # frozen v1 (only to verify it is unchanged)
python ../evaluation/fog_aggregation_study.py --version v2   # regenerates fog_aggregation_results_v2.md
python make_test_data_h.py       # Edge test header 02_Code_Source/edge/test_data.h (DD-9)
python ../tests/run_data_tests.py                            # 13 tests: reproducibility, schema, leakage, coverage, vectors, Edge header
```

`run_data_tests.py` regenerates both datasets and compares them byte for byte (line endings normalised) with the committed files. It fails if a parameter change has not been regenerated and documented. After any change to `gen_config_v2.py`, regenerate v2, the schema ranges and the Fog results, then update sections 4, 5 and 7.

## 11. Open items (external confirmation needed)

| Item | Who | Provisional state |
|---|---|---|
| Label rule v1.1 | The modelling role | Pending written approval; implemented |
| Switch evaluation to v2 via `dataset_io` | The modelling role | Pending; v1 kept |
| Value names, column order | The project lead | v0/v1 names kept (DD-2) |
| Crack gauge range | The project lead, the firmware role | 5 mm provisional (DD-3) |
| Fog aggregation: median K = 12 | The modelling role, the API role | Selected by the study (DD-4); to adopt in the Fog step |
| params v3 (4-spectra averaging) | The project lead, the firmware role | Not recorded as decided; both v3 files exist; the average removes the Fog's sequence false alarms at K = 12 [M-syn] ([dataset_v3.md](dataset_v3.md) §3) |
| Fog K at the live cadence (10.24 s) | The modelling role, the API role (D4) | v3 study: median K = 12 → 34 % of healthy sequences with a false alarm; trimmed K = 24 selected (single-window `f_hz`) |
| Models folder served by `GET /api/modele/latest` | The API role (B4) | `02_Code_Source/cloud/models/` provisional (`fog_model_io.MODELS_DIR`) |
| Z24 note (ALA-2) | The data role | **Done** ([z24_note.md](z24_note.md)); a masonry-specific temperature source is still missing |
| C++ feature parity on 45 vectors (IT-8) | The firmware role | Pending; Python side 45/45 |
| Flash limit for `edge/test_data.h` (ALA-7) | The firmware role | 60 rows, ~1.3 KB under a provisional 8 KB budget (DD-9) |
