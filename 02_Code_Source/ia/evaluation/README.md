# ia/evaluation: studies on the datasets

| File | Role |
|---|---|
| `fog_aggregation_study.py` | Decision D4: which aggregation of single-window `f_hz` the Fog uses. Method fixed before the results (temperature compensation fitted on train rows, causal aggregation, valid windows only). Result: median of K = 12 windows (provisional, README P12). Results in `04_Donnees/dataset_documentation/fog_aggregation_results_v*.md` |

It runs inside the data tests (`ia/tests/run_data_tests.py`, test `fog_study_runs`).

Model evaluation (Edge/Fog/Cloud models, S1–S3 comparison): Planned (Jalon 3, Gantt 6.2 and 7.2).
