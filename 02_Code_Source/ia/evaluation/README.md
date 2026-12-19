# ia/evaluation: studies on the datasets

| File | Role |
|---|---|
| `fog_aggregation_study.py` | Decision D4: which aggregation of single-window `f_hz` the Fog uses. Method fixed before the results (temperature compensation fitted on train rows, causal aggregation, valid windows only). Result: median of K = 12 windows (provisional, README P12). Results in `04_Donnees/dataset_documentation/fog_aggregation_results_v*.md`. **v3 (one row = one telemetry, 14 Dec):** the row spacing is read from `ts_ms`; with single-window `f_hz` the rule selects trimmed K = 24 (median K = 12: 34 % of healthy sequences raise a false alarm); with the 4-spectra average, K = 12 has none (`dataset_v3.md` §3) |

It runs inside the data tests (`ia/tests/run_data_tests.py`, tests `fog_study_runs` and `fog_study_v3_runs`).

Model evaluation (Edge/Fog/Cloud models, S1–S3 comparison): Planned (Jalon 3, Gantt 6.2 and 7.2).
