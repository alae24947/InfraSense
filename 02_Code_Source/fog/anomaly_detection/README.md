# Fog: decision engine (`fog_engine.py`)

The method is that of `ia/evaluation/fog_aggregation_study.py`, selected on validation (decision D4):

1. **Contract validation.** Each message is checked with `scripts/validate_contract.py` rules. An invalid one is rejected and stored with its reason (P20).
2. **Valid window.** A window is valid when it has no MPU error, no DHT error, no overflow and no shock, and `f_hz > 0` (`label_rule.md` §3, `is_flagged`).
3. **Damage estimate.** `d_hat = 1 − f_hz / f_exp(T)`, with `f_exp(T) = a + b·T` from `../temperature_compensation/compensation_v2.json`.
4. **Aggregation.** Median of the last **K = 12** valid windows.
   - The state is 2 (Danger) if the median is ≥ 0.06, 1 (Surveillance) if it is ≥ 0.02, else 0 (Normal). Both thresholds are [A].
   - K = 12 is **provisional** (P12): dataset rows are 10 min apart, live telemetry about 10 s apart.
5. **Output.** One `fog/state` message (QoS 1, retained) per telemetry.
6. **Duplicates.** QoS 1 redeliveries with the same `seq` are stored once.

Unit test: `python 02_Code_Source/scripts/test_fog_engine.py` → **10/10 PASS** [M, synthetic].

| Case | Result |
|---|---|
| Healthy at 10, 20 and 30 °C | Stays Normal |
| Damage ramp 0 → 0.12 | Normal → Surveillance → Danger, no flapping back |
| Flagged windows | Ignored and stored with `valid = 0` |
| Duplicates and invalid messages | Handled as above |
| Every decision | Valid against `fog_state.schema.json` |
