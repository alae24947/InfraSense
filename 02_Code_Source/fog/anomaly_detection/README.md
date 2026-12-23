# Fog: decision engine (`fog_engine.py`)

| File | Role |
|---|---|
| `fog_engine.py` | Decision per building: the **trained state model** of `MODELS_DIR` when one is published (Jalon 3 D4, `with_latest_model`, `set_model` for the hot reload), else the median rule below. With a model, features come from `fog_features.py` with the model's own compensation, K and L; at start-up **no decision is published before K = 12 valid windows** (about 2 min; team decision of 21 Dec, so one bad window cannot raise Danger), then `model:fog-vN`; after a model swap the rule decides until the new model has its history (`median_K12 (model warm-up)`) |
| `fog_features.py` | **Jalon 3 D3:** history features of the Fog model (`d_med, d_mad, d_slope_ph, t_c, crack_med, crack_slope_ph, valid_frac`), standard library only. The **same code** builds the training data (`ia/data_preprocessing/fog_dataset.py`); on 1 800 v3 telemetries its median and state equal `fog_engine.py`'s exactly [M-syn] |
| `fog_model_io.py` | **Jalon 3 D3/D8:** model file format `fog-model-1` (`save`, `load` with sha256 + feature-version checks, `feature_builder`, `predict_state`). Format: `contract/README.md` |

Test: `python 02_Code_Source/scripts/test_fog_model_pipeline.py` → **18/18 PASS** [M-syn].

**Model in the engine (D4):** `python 02_Code_Source/scripts/test_fog_engine_model.py` → **6/6 PASS**: a model published with `retrain.py` is loaded like the service does, and dataset v3 sequences replayed as JSON telemetry give **the same state as the offline evaluation** on every ready telemetry (0 differences on about 1 700), no decision before K valid windows, every `fog/state` valid against the contract (`method` is a free string: no schema change), model switch and fallback to the rule. The service (`fog/service/fog_service.py`) loads the latest model at start (`--rule-only` to keep the rule) and now uses `compensation_v3.json`. Reload without restart and `model_version` in `fog/state`: the API role (D4), through `FogEngine.set_model()`.

The method is that of `ia/evaluation/fog_aggregation_study.py`, selected on validation (decision D4):

1. **Contract validation.** Each message is checked with `scripts/validate_contract.py` rules. An invalid one is rejected and stored with its reason (P20).
2. **Valid window.** A window is valid when it has no MPU error, no DHT error, no overflow and no shock, and `f_hz > 0` (`label_rule.md` §3, `is_flagged`).
3. **Damage estimate.** `d_hat = 1 − f_hz / f_exp(T)`, with `f_exp(T) = a + b·T` from `../temperature_compensation/compensation_v2.json`.
4. **Aggregation.** Median of the last **K = 12** valid windows.
   - The state is 2 (Danger) if the median is ≥ 0.06, 1 (Surveillance) if it is ≥ 0.02, else 0 (Normal). Both thresholds are [A].
   - K = 12 telemetries (2 min at 10.24 s), confirmed on dataset v3 for the rule and the model (D4 recalibration: K = 6, 12, 24 compared on validation, `ia/training/results_fog_state_v3_val.md`).
5. **Output.** One `fog/state` message (QoS 1, retained) per telemetry.
6. **Duplicates.** QoS 1 redeliveries with the same `seq` are stored once.

Unit test: `python 02_Code_Source/scripts/test_fog_engine.py` → **11/11 PASS** [M, synthetic] (incl. the start-up warm-up: one bad first window raises no Danger).

| Case | Result |
|---|---|
| Healthy at 10, 20 and 30 °C | Stays Normal |
| Damage ramp 0 → 0.12 | Normal → Surveillance → Danger, no flapping back |
| Flagged windows | Ignored and stored with `valid = 0` |
| Duplicates and invalid messages | Handled as above |
| Every decision | Valid against `fog_state.schema.json` |
