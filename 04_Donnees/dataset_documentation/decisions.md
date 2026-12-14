# Data decision record (Data role, Alae)

Technical decisions taken by the data owner, with the options compared and the evidence. Numbered **DD-n** so they do not clash with the Team Guide's D1–D7. A decision marked **pending** needs a teammate's confirmation; until then the provisional choice below is what the code implements. **No teammate approval is implied by this file.**

Tags: [M] measured by a script in the repo · [M-syn] measured on synthetic data · [A] assumption · [C] contract.

---

## DD-1. Dataset v2 with a stratified design (4 Dec 2026)

**Problem (v1, measured).** v1 draws fault types and decoupled scenarios at random per sequence. With few sequences in val/test this leaves gaps:
- test has **0 `dropout`** rows and val only **4 `stuck`** rows [M];
- damage-without-crack-opening exists in **2 sequences, both in train**; val and test have none [M];
- the thermal-only decoupling (0.05 mm/°C over the few °C of an 8 h sequence) is about as large as the gauge noise, so it does not test anything [M].

So v1 cannot measure per-type fault detection, and it cannot show whether a model relies on `crack_mm` alone.

**Options.**

| Option | Verdict |
|---|---|
| A. Keep v1, document the gaps | Rejected: the gaps are in the test set, so the evaluation cannot answer D8 or report every fault type |
| B. Try seeds until v1 happens to cover everything | Rejected: seed shopping, fragile, and the coverage is still not guaranteed by design |
| C. More sequences, still random draws | Rejected: lowers the risk but does not remove it; also changes the prevalence at random between splits |
| D. Move sequences between splits after generation | Rejected: breaks the chronological blocks, which is a leakage risk |
| **E. Stratified design: fixed counts per split + balanced fault pool** | **Chosen** |

**Design (E), implemented in `generate_v2.py` / `gen_config_v2.py`:**
- **Fault types:** each fault sequence holds exactly 3 **non-overlapping** episodes. Their types are dealt from a pool holding every type equally often **within each split**: train 72 episodes (12 per type), val and test 18 (3 per type). Result: at least 18 rows per type per split [M].
- **`no_crack_gauge`** (crack sequence, `d > 0`, the gauge does not see the opening): 25 % of crack sequences in **every** split, at least 1 per building per split. Val/test crack sequences go from 2 to 4 per building to make room.
- **`benign_crack`** (healthy sequence, the gauge opens like a damage ramp, `d = 0`): 20 % of healthy sequences in every split. It **replaces** v1's thermal-only scheme. The opening amplitude is drawn in the same range as the damage term (0.35 to 0.60 mm), so a crack-only rule cannot tell them apart.
- **Same prevalence in every split**, so there is no distribution shift between train and test.
- **`crack_stuck` freezes the last valid reading**, instead of v1's arbitrary `base + 0.1` mm.
- **Unchanged from v1** (imported, with an assertion against changes): window model, temperature, shocks, features, label thresholds, the 18 columns, chronological blocks and gaps, all v1 checks.
- **Design metadata** (variant, dmax, fault episodes) goes to `dataset_v2_sequences.csv`, **not** into the 18-column contract file. That file is for evaluation only.

**Evidence the fix works [M-syn].** A crack-only rule tuned on train, tested on v2 test rows:

| Subset | Effect |
|---|---|
| Normal sequences | 14.5 % false alarms, 93 % of damaged rows detected |
| `benign_crack` | **67 % false alarms** |
| `no_crack_gauge` | **only 49 % of damaged rows detected** |

v1's test set could not show this weakness. `crack_mm` vs `d` correlation: 0.76 in v1, 0.58 in v2 (0.87 on non-variant sequences).

**Cost.** v2 has 14,784 rows and 248 sequences (v1: 13,824 / 240). The sequence split is 168/40/40 instead of 168/36/36; the time blocks stay 70/15/15.

**Consequence (DD-7).** v2 becomes the evaluation dataset. v1 stays frozen and byte-reproducible for runs already made on it.

## DD-2. CSV value names: keep the v0/v1 vocabulary (3 Dec, confirmed 4 Dec)

**Options:** (A) keep `building1/2` and `healthy/shock/sensor_fault/crack_progression`; (B) switch to `b1/b2` and `normal/shock/fault/crack`; (C) integer codes.

**Chosen: A.**
- **No spec mandates B.** The B words came from an earlier draft generator, not from the contract. `params.json` has no column list and the contract README is empty.
- **The only loader known to the team (Maroua's, reported) reads A.**
- **A keeps v0, v1 and v2 comparable.**
- **A's names are self-describing:** `sensor_fault` says more than `fault`.
- **C would hide meaning in a codebook.**

Switching to B would mean regenerating the data and changing the loaders, with no technical benefit.

**How consistency is enforced.** The vocabulary lives in one place: the `values` lists of `dataset_v*_schema.json`. `dataset_io.load()` rejects any file whose values differ, and the test suite checks that a renamed value is rejected.
**Pending:** Sabrina's confirmation, as contract owner. If she imposes B, the change is the two dictionaries in the generator config plus the schema `values`, followed by regeneration.

## DD-3. Crack gauge range: 0 to 5 mm, provisional (4 Dec)

**Evidence available.**
- `02_Code_Source/edge/config.h` in the repo is **empty**.
- The only device-side figure is a firmware mapping ADC 0..4095 → 0.0..5.0 mm, **reported** by Yasmine and not verifiable in the repo.
- v1's 12 mm is v0 heritage with no source.
- The contract has a `TODO` for the potentiometer.

**Data fact [M].** Outside faults, `crack_mm` never exceeds 1.09 mm (v1) or 1.00 mm (v2). The range therefore only sets the out-of-range fault rails (`crack_oor`) and the clipping of `drift`. It does not affect normal readings or labels.

**Chosen:** 0 to 5 mm in v2 (`gen_config_v2.CRACK_RANGE_MM`), tagged **[A, provisional]**. It is the only value tied to the actual device. v2 clips every reading to the range, and the schema declares `valid_range` [0, 5], enforced by the loader. **v1 is not changed** (12 mm, frozen).
**Pending:** Sabrina (contract) and Yasmine (firmware) to state the real range. If it differs, change one constant and regenerate v2.

## DD-4. Fog aggregation: median of the last 12 valid windows (4 Dec)

**Question.** Is K = 12 justified, and is the median the right statistic?

**Study:** `02_Code_Source/ia/evaluation/fog_aggregation_study.py`; results generated into `fog_aggregation_results_v2.md` (and `_v1.md`).
- Frequency path only, temperature compensation fitted on train.
- Flagged rows removed; causal windows inside a sequence.
- 26 strategies: single window; mean, median, 20 % trimmed mean, EWMA and median + 2-step confirmation, each for K = 3, 6, 12, 18 and 24.
- All strategies scored on the same rows.
- **Selection rule fixed in advance:** best validation macro-F1 with row false-alarm rate H1 ≤ 5 % [A: no project target found in the repo].

**Result [M-syn], v2.** The rule selects **median K = 12**; v1 selects the same, independently.

| Strategy (v2) | Val macro-F1 | Val H1 | Val seq. FA | Test macro-F1 | Test H1 | Test seq. FA | Test delay to Surveillance |
|---|---|---|---|---|---|---|---|
| single window | 0.673 | 23.3 % | 100 % | 0.680 | 22.9 % | 86 % | 5 min |
| median K=6 | 0.838 | 5.8 % | 25 % | 0.867 | 7.6 % | 28 % | 0 min |
| **median K=12** | **0.834** | **4.3 %** | **14 %** | **0.898** | **2.4 %** | **0 %** | **20 min** |
| median K=24 | 0.751 | 0.9 % | 0 % | 0.830 | 0.6 % | 0 % | 95 min |

"Seq. FA" is the share of healthy, shock and fault sequences with at least one false alarm. Delays are in dataset time (rows are 10 min apart).

**Trade-offs.**
- **K ≤ 6** fails the false-alarm limit: about 1 healthy sequence in 4 raises a false alarm.
- **K ≥ 18** keeps false alarms near zero but loses Danger recall (40 to 50 % on val) and doubles or triples the delay, because the median lags a growing damage.
- **Mean and EWMA** are hurt by outlier windows (disturbance, weak shocks the detector misses).
- **The 20 % trimmed mean** with K = 12 ties the median (val F1 0.832 vs 0.834) with fewer sequence-level false alarms. The median is kept because the rule says so, and because a median is simpler and identical to implement on the Fog and in tests.
- **The +confirm2 hysteresis** lowers false alarms slightly but adds delay. It is not needed at K = 12.

**How to read K and the delay in deployment.** K counts **independent single-window estimates**, which is what drives the statistics. In v1/v2 rows are 10 min apart, so K = 12 is 2 h of dataset time. On the device a telemetry arrives every 4 windows, so the wall-clock delay is much shorter. If params v3 averages 4 spectra per telemetry, the resolution test suggests about 6 telemetries give similar statistics (`resolution_test.py`). Real damage develops over weeks, so a delay of minutes to hours does not matter; false alarms do.

**Uncertainty.** Val and test hold 8 crack sequences each, so these rates move by several points from one seed to another. The ranking (K = 12 at the knee of the curve) is stable on v1 and v2. **Pending:** Maroua and Kaouther to adopt it in the Fog step; Maroua's own models may re-tune K on validation.

## DD-5. One loader, the schema as single source of truth (4 Dec)

**Problem.** Names, vocabularies and model inputs were listed in four places (generator config, schema, docs, the reported loader). The team's training and evaluation code is not in the repo yet: `ia/training`, `ia/evaluation` and `fog/*` only have empty READMEs.

**Chosen.** `02_Code_Source/ia/data_preprocessing/dataset_io.py`:
- `load()` validates columns and order, vocabularies, the label rule against `d_true`, fault consistency, one split per sequence and the gauge range;
- `add_flags()` adds `is_fault`, `is_flagged` and `is_damaged`;
- `xy()` selects inputs **by name** from the schema and refuses forbidden columns.

This makes forbidden-input leakage a hard error in any code that uses the loader, not only inside the generator.

## DD-6. Label rule v1.1 (4 Dec)

See [label_rule.md](label_rule.md), "Changes" section. **Pending:** Maroua's written approval.

## DD-7. v2 is the evaluation dataset; v1 frozen (4 Dec)

This updates D7 ("v1 is the only evaluation dataset"). v1 has the gaps of DD-1 in its test set, and v2 fixes them without changing physics, columns or labels. v1 stays in the repo, byte-reproducible (the test suite checks it), for comparison with any result already computed on it.
**Pending:** Maroua to switch her evaluation to `dataset_v2.csv` through `dataset_io.load("v2")`.

## DD-8. Temperature slopes kept after the Z24 review (4 Dec)

**Evidence** ([z24_note.md](z24_note.md)):
- Concrete frequencies fall by −0.11 to −0.15 %/°C (Xia et al. 2012).
- Z24 is linear above 0 °C, with a bilinear knee at 0 °C caused by the asphalt (Peeters & De Roeck 2001, as reported).
- No source for masonry was found.

**Options:**
- **(A)** Move the v2 slopes into the concrete range (for example −0.12 / −0.15) and regenerate.
- **(B)** Keep −0.10 / −0.12, retagged "[A], consistent with [S] for concrete".

**Chosen: B.** Our values already sit at the edge of the only sourced range, and that range is for concrete, not masonry. Moving them would trade one unsourced number for another and churn every published figure.

A sensitivity run backs this: regenerating v2 with −0.15 or −0.05 %/°C gives the same Fog choice (median K = 12, test macro-F1 0.886 and 0.880 vs 0.898; H1 2.4 to 2.6 %), because the Fog fits its own compensation on train [M-syn].

**Revisit** if a masonry source appears.

## DD-9. Edge test header `test_data.h` (ALA-7, 4 Dec)

**Purpose.** An on-device check of the Edge shock and sensor-fault logic against labelled rows (hand-off H7).

**Choices:**
- **Test split only.** The Edge models are fitted and tuned on train/val.
- **Three balanced classes:** normal (no shock, no fault), shock, fault. The Edge's jobs are shock **and** fault detection (D2), so "normal vs shock only" (the older plan) would leave the fault path untested. Faults are spread over all 6 types and every class over both buildings; the selection is deterministic (seed 2027).
- **Content:** the 4 contract features in contract order + `shock_label`, `fault_type` code, `state_label` and `seq_id` for traceability.
- **Default size:** 20 rows per class = 60 rows, about 1.3 KB of flash data (header text 5.7 KB). `--per-class` changes it.
- **Flash budget 8 KB, provisional [A].** The generator refuses to write a larger table. The reported Edge limit is < 100 KB for the model, and the table must stay a small part of it.

**Alternatives rejected:**
- Raw 256-sample windows: 1 KB each, and contrary to D2 (the Edge consumes features).
- Random rows without balancing: shocks and faults would be rare.

**Pending:** Yasmine's real Flash limit, and confirmation that `test_row_t` suits the firmware.
**Note:** stuck MPU windows export `rms_g ≈ 3e-16` (the float64 residue of removing the mean of a constant). This is the degenerate case already covered by IT-8 vector `flat_float_residue`.



---

## Jalon 3: one-line decisions (all members, dated, author in brackets)

 - 13 Dec 2026 [Maroua, B2]: the Edge model is called through a stable wrapper `edge_model_predict(const float x[4])` in `edge/model_edge.h` (not the exporter's class name), inputs raw `{rms_g, peak_g, crest, f_hz}`, output 0 normal / 1 shock; a stub (rule `peak_g >= 0.05 g`) is published first so that D1 can start; target = `shock_label` only (faults stay on flag bits).
- 14 Dec 2026 [Maroua, B2]: the compressed forest is exported with our own `ia/quantization/export_edge_model.py` instead of micromlgen (1.1.28, 2022: not in the pinned requirements, not installable in our checked environment, and its forest uses a majority vote while scikit-learn averages probabilities); the export reproduces scikit-learn exactly (C/Python parity checked). Compression = pruning (8 trees, depth 6 vs 100 full-depth trees), F1 loss measured on validation over 5 seeds; not int8 (P25). Model choice frozen on validation before the single test run.
