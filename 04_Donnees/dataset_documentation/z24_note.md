# Z24 note (ALA-2): what the Z24 benchmark supports, and what it does not

**Author:** Alae (Data role). **Sources accessed:** 4 December 2026.
**Bottom line.** **Z24 is a post-tensioned concrete box-girder bridge, not a masonry building.** It supports one part of the method, temperature compensation of natural frequencies, and nothing else. Its data cannot be redistributed, so it is **not** in this repo or in the final ZIP. It only sources the temperature assumptions of our generator.

Tags: **[S]** sourced (citation given) · **[A]** assumption · **[M-syn]** measured on our synthetic data.

---

## 1. Verified facts, with sources

| # | Fact | Source |
|---|---|---|
| V1 | Z24 was "a classical post-tensioned concrete two-cell box-girder bridge", a 30 m main span with two 14 m side spans, built in 1963 and demolished at the end of 1998 (Switzerland) | KU Leuven, Z24 benchmark page [1] |
| V2 | Monitored for about one year before demolition, within the European Brite-EuRam project SIMCES (BE96-3157), coordinated by KU Leuven | [1], [2] |
| V3 | Every hour: 10 scans of environmental data from 48 sensors, and 8 averages of 8192 acceleration samples from 16 accelerometers. Air temperature, humidity, rain, wind speed and direction were measured, and temperature at many points of the structure | [1] |
| V4 | Progressive damage tests (about one month, August to September 1998): 65,536 samples at **100 Hz** with a 30 Hz anti-aliasing filter | [1] |
| V5 | **Access and license:** registration form, then download. Non-commercial research only; KU Leuven Structural Mechanics Section to be acknowledged; their publications cited; **data may not be transferred to third parties** | [1] |
| V6 | Frequency changes are mostly caused by temperature; the frequency–temperature relation is **bilinear with a knee at 0 °C**, due to the asphalt layer stiffening when cold | [2], as reported by [3] and [4] |
| V7 | Below 0 °C, the first two frequencies rose by about 10 % between 0 and −7 °C. **Above 0 °C** the first frequency decreased *slightly* as the wearing-surface temperature rose, while the second increased slightly with the deck soffit temperature | [2], as reported by [4] |
| V8 | Concrete: natural frequencies fall by about **0.15 % per °C** (theory: half of concrete's modulus thermal coefficient, θE ≈ −0.30 %/°C). A laboratory RC slab gave **0.11 to 0.14 %/°C** (mean 0.12 %); a large concrete tower gave **−0.15 %/°C**. Steel: about 0.02 %/°C | [4] (not Z24) |

V6 and V7 come from the primary paper [2] **as reported by** two secondary sources ([3] a KU Leuven paper, [4] a peer-reviewed review). I could not read [2] itself: Wiley is paywalled and ResearchGate refused access. Its exact regression slopes above 0 °C are therefore **not** quoted here.

## 2. Assumptions in our generator, and what Z24 changes

| Parameter (`gen_config_v2.py`) | Value | Tag before | Tag now | Why |
|---|---|---|---|---|
| Frequency–temperature model | linear, `f0·(1 + slope·(T − 20))` | [A] | **[A], consistent with [S]** | Z24 is linear above 0 °C (V6). Our temperatures stay at 8 to 32 °C (Algiers-like, no frost), so the bilinear knee never applies |
| Sign of the slope | negative (warmer → lower frequency) | [A] | **[A], consistent with [S]** | Material modulus decreases with temperature (V8). Z24's first mode above 0 °C also decreased (V7) |
| Slope magnitude | −0.10 %/°C (building1), −0.12 %/°C (building2) | [A] | **[A], close to [S] for concrete** | The concrete range is −0.11 to −0.15 %/°C (V8); our values sit at the low end. **No source for masonry was found**, so the values stay [A] for a masonry building |
| Temperature dominates damage-like changes | built into the dataset | [A] | **consistent with [S]** | V6, [2] |
| 100 Hz sampling | contract | [C] | [C] (Z24 used 100 Hz for its damage tests, V4; a coincidence, not a source for our choice) | – |

**Decision (DD-8): keep the v2 slopes; do not regenerate.**
1. They agree with the only sourced range (concrete).
2. No masonry source exists to replace them.
3. The result does not depend on the exact slope: the Fog fits its own compensation on train, and a sensitivity run [M-syn] gives the same choice, median K = 12, at every slope tested:

| Slopes used (building1 / building2) | Fitted on train | Selected | Test, median K = 12 |
|---|---|---|---|
| −0.10 / −0.12 %/°C (v2) | −0.109 / −0.134 | median K = 12 | macro-F1 0.898, H1 2.4 % |
| −0.15 / −0.15 (top of the concrete range) | −0.151 / −0.165 | median K = 12 | 0.886, 2.6 % |
| −0.05 / −0.05 (half) | −0.063 / −0.066 | trimmed K = 12 (median within 0.01) | 0.880, 2.6 % |

If the team obtains a masonry-specific source, change `BUILDINGS` in `gen_config_v2.py`, regenerate v2 and re-run the tests and the Fog study.

## 3. Unknown or not verified

| Item | Status |
|---|---|
| Exact Z24 regression slopes above 0 °C (Hz/°C per mode) | **Not found.** Only in [2] (paywalled) or Peeters' PhD thesis (not accessed) |
| Z24 natural frequencies (Hz) | Not verified from a source I could read; not used |
| Sampling rate of the one-year monitoring data | Not stated on [1] (only the damage tests' 100 Hz) |
| Total size and file format of the official data | Not stated on [1] |
| Third-party copies (e.g. Hugging Face) | **Not used:** the license forbids transfer to third parties (V5), so such copies are not an authorised source, and their descriptions were not checked |
| A secondary figure of "about 1 ‰ per °C" above 0 °C (Nguyen et al. 2017, quoted on a course page) | Secondary, not checked against the original; not used |
| Temperature effect on **masonry** frequencies | **Not found.** This is the main remaining gap |

## 4. Role and limits in InfraSense (for the report)

- **What Z24 supports.** Temperature changes a structure's natural frequencies by as much as, or more than, real damage does, so frequencies must be **temperature-compensated** before any damage decision. That is our Fog design: compensate f(T) learned on healthy data, then aggregate (DD-4).
- **What Z24 does not support.**
  - Masonry behaviour; our two buildings' f0 (6.84 and 9.10 Hz, still [A]).
  - Damping and noise levels.
  - The damage-to-frequency mapping of our labels.
  - The crack gauge.
- **Why we don't use Z24 data directly.** It is a concrete bridge (wrong structure), access is by registration for non-commercial research, and **it may not be redistributed**, so it cannot be part of a submitted repo or ZIP.
- **Wording for the report:** "The temperature dependence of the simulated frequencies (linear, −0.10 to −0.12 %/°C) is consistent with values reported for concrete structures (−0.11 to −0.15 %/°C, Xia et al. 2012) and with the linear regime above 0 °C observed on the Z24 bridge (Peeters & De Roeck 2001). No equivalent figure was found for masonry; the values remain assumptions for our buildings."

## References

[1] KU Leuven, Structural Mechanics Section. *Z24 Bridge benchmark.* https://bwk.kuleuven.be/bwm/z24 (accessed 4 Dec 2026).
[2] B. Peeters, G. De Roeck. One-year monitoring of the Z24-Bridge: environmental effects versus damage events. *Earthquake Engineering and Structural Dynamics* 30(2):149–171, 2001. doi:10.1002/1096-9845(200102)30:2<149::AID-EQE1>3.0.CO;2-Z. *Not read in full* (paywalled); content taken from [3] and [4].
[3] V. Meruane, W. Heylen. Damage assessment of a bridge under varying environmental conditions. KU Leuven repository (Lirias), https://lirias.kuleuven.be/retrieve/47ee1286-21dd-4b10-8cfe-d6218a074a9a (accessed 4 Dec 2026). Section 1 reports [2]'s bilinear relation with a knee at 0 °C caused by the asphalt layer.
[4] Y. Xia, B. Chen, S. Weng, Y.-Q. Ni, Y.-L. Xu. Temperature effect on vibration properties of civil structures: a literature review and case studies. *Journal of Civil Structural Health Monitoring* 2(1):29–46, 2012. doi:10.1007/s13349-011-0015-7. Pre-published version read: https://ira.lib.polyu.edu.hk/bitstream/10397/6738/1/Temp%20review%20and%20case%20studies.pdf (accessed 4 Dec 2026).
