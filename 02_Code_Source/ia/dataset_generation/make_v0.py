import numpy as np
import pandas as pd
from pathlib import Path

rng = np.random.default_rng(42)              # fixed seed = same CSV every run

F0    = {"building1": 6.84, "building2": 9.10}   # Hz at 20 C  (v0 assumption)
SLOPE = -0.012                                    # Hz per C    (v0 assumption)
CYCLE = ["healthy", "shock", "crack_progression", "sensor_fault"]
T0    = 1_790_000_000_000                         # epoch ms (UTC)
rows  = []

for i in range(24):                          # 24 sequences x 40 rows = 960 rows
    base  = CYCLE[i % 4]
    bldg  = "building2" if i % 3 == 0 else "building1"      # both buildings in every split
    split = "train" if i < 16 else "val" if i < 20 else "test"   # whole sequences only
    for k in range(40):
        n = i * 40 + k
        hour = (n * 10 / 60) % 24                                 # 1 row = 10 min
        t_c = 20 + 8 * np.sin(2 * np.pi * (hour - 9) / 24) + rng.normal(0, .3)
        rh  = 55 - (t_c - 20) + rng.normal(0, 2)
        f_h = F0[bldg] + SLOPE * (t_c - 20)                       # healthy frequency
        dmg = 0.10 * k / 39 if base == "crack_progression" else 0.0   # up to -10% freq
        crack = 0.3 + 5 * dmg + rng.normal(0, .02)
        f = f_h * (1 - dmg) + rng.normal(0, .03)
        rms = abs(rng.normal(.004, .0005))
        crest = rng.normal(4.5, .4)
        regime = "crack_progression" if base == "crack_progression" else "healthy"
        shock = 0
        if base == "shock" and rng.random() < .25:
            regime, shock = "shock", 1
            rms = rng.uniform(.01, .03)
            crest = rng.uniform(7, 12)
            f += rng.normal(0, .3)
        if base == "sensor_fault" and rng.random() < .2:
            regime = "sensor_fault"
            f = rng.uniform(1, 20)
            crack = rng.choice([0.0, 12.0])
        resid = abs(f - f_h)
        state = 0 if regime != "crack_progression" else (0 if resid < .15 else 1 if resid < .40 else 2)
        rows.append(dict(
            seq_id=i, bldg=bldg, ts_ms=T0 + n * 600_000,
            t_c=round(t_c, 2), rh=round(rh, 1), crack_mm=round(crack, 3),
            rms_g=round(rms, 5), peak_g=round(rms * crest, 5),
            crest=round(crest, 2), f_hz=round(f, 3),
            f_healthy_hz=round(f_h, 3), regime=regime,
            shock_label=shock, state_label=state, split=split))

cols = ["seq_id", "bldg", "ts_ms", "t_c", "rh", "crack_mm", "rms_g", "peak_g",
        "crest", "f_hz", "f_healthy_hz", "regime", "shock_label", "state_label", "split"]
df = pd.DataFrame(rows)[cols]

out = Path(__file__).resolve().parents[3] / "04_Donnees" / "dataset_v0.csv"   # single CSV location (D7)
df.to_csv(out, index=False)
print("saved", out, "->", len(df), "rows")
print(df.groupby(["split", "regime"]).size().unstack(fill_value=0))
print(df.groupby(["split", "bldg"]).size().unstack(fill_value=0))