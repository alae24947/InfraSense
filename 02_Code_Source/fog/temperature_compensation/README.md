# Fog: temperature compensation

`fit_compensation.py` fits `f_exp(T) = a + b·T` per building on **dataset v2, train split only**. It uses the rows with state 0, not flagged and `f_hz > 0`, with one 3-MAD pass, reusing `compensation()` from `ia/evaluation/fog_aggregation_study.py`. The result goes to `compensation_v2.json`, which the Fog service loads.

```bash
python 02_Code_Source/fog/temperature_compensation/fit_compensation.py
```

Result [M-syn], fitted on synthetic data:

| Building | f_exp(T) | f at 20 °C |
|---|---|---|
| building1 | 6.9755 − 0.007465·T Hz | 6.826 Hz |
| building2 | 9.3312 − 0.012171·T Hz | 9.088 Hz |

Limits:
- The slope sign is an assumption. Masonry towers often show frequency **rising** with temperature, with a 1–2 h lag (P23).
- Jalon 3 runs a sensitivity test with α > 0. The method is data-driven, so it adapts to either sign.
