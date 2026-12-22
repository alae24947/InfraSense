# dataset_v0.csv (frozen, not for final evaluation)

**Status:** frozen. Kept only because the modelling role's first pipeline used it (hand-off H4). **v1 (`../dataset_v1.csv`) is the only dataset used for evaluation** (decision D7).

## Content [M]
- 960 rows, 15 columns, 24 sequences (train 16, val 4, test 4; 640 / 160 / 160 rows).
- Columns: `seq_id, bldg, ts_ms, t_c, rh, crack_mm, rms_g, peak_g, crest, f_hz, f_healthy_hz, regime, shock_label, state_label, split`.
- `bldg`: `building1`, `building2`. `regime`: `healthy` 603, `crack_progression` 240, `sensor_fault` 67, `shock` 50 rows.
- `state_label`: 0 = 768, 1 = 83, 2 = 109 rows. `shock_label = 1`: 50 rows.

## Known flaws (why v0 must not be used for final results)
- **Crude physics:** the features `rms_g, peak_g, crest, f_hz` were drawn from random numbers, not computed from raw windows with `features.py`.
- **Trivially separable faults:** every `sensor_fault` row has `crack_mm` equal to 0 or 12 mm, while every other row lies between 0.23 and 0.83 mm. A model can detect faults with one threshold on `crack_mm`.
- **Labels flip from row to row:** in crack sequences `state_label` comes from `|f_hz - f_healthy_hz|` with absolute thresholds 0.15 / 0.40 Hz, and `f_hz` already contains noise (σ 0.03 Hz), so the label follows the noise, not the noise-free damage fraction.
- **Linear temperature slope** of −0.012 Hz/°C for both buildings, daily cycle only (no season).
- **Unsourced assumptions:** all parameters are [A]; none is [S].
- No `fault_type`, `fault_sensor` or `d_true` columns.

Generator: `02_Code_Source/ia/dataset_generation/make_v0.py` (seed 42, kept for history). It writes to `04_Donnees/dataset_v0.csv` and reproduces the frozen file byte for byte [M, 3 Dec 2026].
