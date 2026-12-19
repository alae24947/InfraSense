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

**Dataset v3 (14 Dec 2026):** `python 02_Code_Source/fog/temperature_compensation/fit_compensation.py --version v3` → `compensation_v3.json` (building1 6.9596 − 0.006530·T Hz, building2 9.3175 − 0.011465·T Hz [M-syn]). A Fog model (D3/D4) must use the compensation stored in its own `metadata.json`.

Limits:
- The slope sign is an assumption. Masonry towers often show frequency **rising** with temperature, with a 1–2 h lag (P23).
- Jalon 3 runs a sensitivity test with α > 0. The method is data-driven, so it adapts to either sign. **Done 14 Dec on `dataset_v3_alpha_pos.csv`:** fitted slope +0.00696 Hz/°C, same Fog performance as α < 0 [M-syn] (`04_Donnees/dataset_documentation/dataset_v3.md` §4). The 1–2 h lag is not simulated.
