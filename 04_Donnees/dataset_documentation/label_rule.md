# Label rule and evaluation protocol (ALA-6), v1.1

**Status:** proposal by the data role (data owner), 4 Dec 2026. **the modelling role's written approval is pending.** Until she approves, this is the reference used by the generators, the shared loader and the documentation, not an agreed team rule.
**Applies to:** `dataset_v2.csv` (evaluation dataset, DD-7) and `dataset_v1.csv` (frozen); same columns and labels.
**Implemented in:**
- the generators (`generate_v1.py`, `generate_v2.py`), which stop if `state_label` does not follow section 2;
- the shared loader `02_Code_Source/ia/data_preprocessing/dataset_io.py`, which validates files, adds the section 3 flags and selects inputs by name.

**the modelling role's training and evaluation code is not in the repo yet**, so compatibility with it cannot be tested. Sections 3 and 4 are written to be implemented through `dataset_io`.

Tags: **[A]** assumption, **[C]** contract value, **[M]** / **[M-syn]** measured by a script on (synthetic) data.

---

## 1. Ground truth

Every row is one raw 256-sample window. Labels come from **what the generator injected**, never from the computed features, so sensor noise never changes a label.

| Hidden quantity | Meaning |
|---|---|
| `d_true` | Noise-free damage fraction `d = 1 − f_damaged / f_healthy(T)`. 0 outside crack sequences. In crack sequences `d = dmax·(i/(n−1))^1.5`, `dmax` in [0.07, 0.12] [A]. |
| injected shock | Damped sinusoid added to this window, peak 0.03 to 0.30 g [A]. |
| injected fault episode | Consecutive rows inside a `sensor_fault` sequence (v2: 3 non-overlapping episodes of 5 to 12 rows). |

## 2. Row labels

| Column | Values | Rule |
|---|---|---|
| `state_label` | 0 Normal, 1 Surveillance, 2 Danger | `2` if `d_true ≥ 0.06`, else `1` if `d_true ≥ 0.02`, else `0` [A] |
| `shock_label` | 0 / 1 | `1` iff a shock was injected in this window |
| `fault_type` | `none`, `stuck`, `dropout`, `spike`, `drift`, `crack_oor`, `crack_stuck` | Injected fault on this row; `none` outside fault episodes |
| `fault_sensor` | `none`, `mpu6050`, `crack` | Sensor affected; `none` iff `fault_type = none` |
| `regime` | `healthy`, `shock`, `sensor_fault`, `crack_progression` | Scenario of the **whole sequence**, not a row label: most rows of a `shock` or `sensor_fault` sequence have no shock or fault. Never score against `regime`. |

**Independence rule (D3).** `state_label` is the structural truth on **every** row, shock and fault rows included. A shock or a sensor fault never changes it; for example, 84 shock rows in v2 lie in state 1 or 2 [M].

**Why a damage fraction, not v0's Hz thresholds.** v0 put absolute thresholds (0.15 / 0.40 Hz) on noisy frequencies, so labels flipped from row to row and meant different damage in the two buildings. A fraction is noise-free and building-independent: 2 % is 0.137 Hz at 6.84 Hz and 0.182 Hz at 9.10 Hz.

**Why 2 % and 6 %** [A].
- 2 % is close to the 0.15 Hz drop (2.2 % at 6.84 Hz) that a median of 12 single windows separates from healthy (94 % detected, 10 % false alarms [M-syn], `resolution_test.py`).
- 6 % leaves a Surveillance band before Danger inside the simulated `dmax` range of 7 to 12 %.

Neither value is sourced. If they are tuned, that happens on validation only, then they are frozen before test, and the generator constants and this file change together.

## 3. Derived flags (computed by `dataset_io.add_flags`, not stored)

| Flag | Definition | Used for |
|---|---|---|
| `is_fault` | `fault_type != "none"` | Fault-detector truth; Fog gate. There is **no `sensor_fault` column**. |
| `is_flagged` | `is_fault or shock_label == 1` | Windows the Fog must not use for the structural decision |
| `is_damaged` | `state_label > 0` | Binary structural alarm |

Shocks are flagged as well as faults. In a shock window `rms_g` and `peak_g` are dominated by the event, so the Fog should not mix it into a structural estimate. The modelling role's pipeline also treats shocks as flagged (reported).

## 4. Evaluation protocol

1. **Split:** use the `split` column. Never a random split, never a re-split by row.
2. **Inputs:** `dataset_io.xy()` selects `t_c, crack_mm, rms_g, peak_g, crest, f_hz` by name. It refuses `rh, f_healthy_hz, d_true, regime, fault_type, fault_sensor, shock_label, state_label, seq_id, bldg, ts_ms, split`, and every column of `dataset_v2_sequences.csv`.
3. **Fitting:** scalers and temperature compensation on **train** only. Thresholds, K and any hyper-parameter on **validation** only. **Test** used once, for the final configuration.
4. **Edge models** (4 features): shock truth = `shock_label`, fault truth = `is_fault`, on every row. Report recall **per `fault_type`**; v2 guarantees every type in every split.
5. **Fog structural state**, reported in two ways:
   - **(a) Clean:** `is_flagged` rows removed from the aggregation input and from scoring. This measures the structural method alone.
   - **(b) End-to-end:** the gate uses the **Edge detector's output**, not the truth. Missed flagged rows stay in the aggregation and falsely flagged rows are dropped. Scored on rows with `is_fault = False`, because a faulty sensor gives no structural information.
6. **Aggregated decisions (D4, DD-4).**
   - **Causality:** the decision at row *i* uses only valid rows **up to and including *i*** of the same sequence (each sequence is a separate time fragment).
   - **Default aggregator:** the **median of the last K = 12 valid windows** (selected on validation, DD-4); K may be re-tuned on validation.
   - **Before K valid rows exist**, there is no decision and the state stays Normal. These rows are **excluded from row-level scoring**; the delay metrics below still cover them.
   - **Truth for scoring:** `state_label` of row *i*.
7. **Metrics.**
   - **Row level:** per-class precision, recall and F1; macro-F1; confusion matrix. Never accuracy alone: state 0 is 75 % of v2 test rows [M].
   - **False-alarm rate H1:** share of valid rows with `state_label = 0` for which the Fog outputs 1 or 2. Working target **≤ 5 %** [A]; no project target is written in the repo.
   - **Sequence false alarm:** share of non-crack sequences with at least one false alarm. This is what an operator sees.
   - **Detection delay:** per crack sequence, the time from the first row with `state_label ≥ 1` (or 2) to the first alarm at that level, in dataset minutes (10 min per row). Also report the number of crack sequences never detected.
8. **Ablations (D8), made measurable by v2.** Report every Fog model with and without `crack_mm`, frequency-only, and with and without temperature compensation. Also report two subsets, using `dataset_v2_sequences.csv` (evaluation only):
   - **H1 on `benign_crack` sequences:** a model that leans on `crack_mm` will false-alarm here.
   - **Recall on `no_crack_gauge` sequences:** a model that needs `crack_mm` will miss damage here.

## 5. Not covered by this rule

- **Persistence and hysteresis** belong to Fog logic, not to labels. The 2-step confirmation was tested and is not needed at K = 12 (DD-4).
- **Real damage** grows over months; crack sequences are accelerated to 20 h. Labels describe a simulated scenario, not a calibrated building.
- **`stuck` / `dropout` windows** are degenerate (`crest = 0`, `f_hz = 0`). Their `state_label` is still the truth, but no model can infer it from them, which is why they are flagged.

## 6. Changes from v1.0 (3 Dec)

- **Scope:** v2 added as the evaluation dataset; the rule now points to the shared loader.
- **Sequence-level false alarm and detection delay** added. Row scores alone hid the lag of the aggregation and the alarms an operator would see.
- **Aggregation:** the provisional "start from K = 12" became the median K = 12 selected by the study (DD-4). Rows before K valid windows are now excluded from row scoring; v1.0 scored them as Normal, which flattered large K.
- **Protocol (b):** the scoring set is now stated (`is_fault = False`).
- **Per-type fault recall and the v2 variant subsets** (`benign_crack`, `no_crack_gauge`) are required; v1 could not provide them.
- **H1 target** made explicit as an assumption (≤ 5 %) instead of being implied.

## 7. Approval

| Who | What | Status |
|---|---|---|
| The data role | Proposal, implementation, automatic checks | Done, 4 Dec 2026 |
| The modelling role | Written OK on sections 2 to 4, or requested changes | **Pending** |
| The project lead | Informed (labels are not contract fields) | Pending |
