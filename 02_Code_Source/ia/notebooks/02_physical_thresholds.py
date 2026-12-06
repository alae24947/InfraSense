"""Mesures physiques et seuils candidats. Train+val uniquement (test interdit)."""
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
df = pd.read_csv(ROOT / "04_Donnees" / "dataset_v0.csv")
tv = df[df["split"].isin(["train", "val"])].copy()
tr = tv[tv["split"] == "train"]

print("1. PLAGES PHYSIQUES")
print(tv[["t_c", "rh", "crack_mm", "rms_g", "peak_g", "crest", "f_hz"]]
      .agg(["min", "median", "max"]).round(4).T)

print("\n2. COMPENSATION PAR BATIMENT (train, healthy)")
coef = {}
for b, g in tr[tr["regime"] == "healthy"].groupby("bldg"):
    s, i = np.polyfit(g["t_c"], g["f_hz"], 1)
    coef[b] = (s, i)
    r2 = np.corrcoef(g["t_c"], g["f_hz"])[0, 1] ** 2
    print(f"{b}: f = {s:.5f}*T + {i:.4f} | {100*s/g['f_hz'].mean():.3f} %/C | R2={r2:.3f}")

tv["f_exp"] = [coef[b][0] * t + coef[b][1] for b, t in zip(tv["bldg"], tv["t_c"])]
tv["ratio"] = tv["f_hz"] / tv["f_exp"]

print("\n3. RATIO PAR ETAT (hors panne et choc)")
ok = tv[~tv["regime"].isin(["sensor_fault", "shock"])]
print(ok.groupby("state_label")["ratio"].describe().round(4))
print(ok.groupby("state_label")["crack_mm"].agg(["min", "max"]).round(3))
hh = ok[ok["regime"] == "healthy"]
print("healthy ratio min =", round(hh["ratio"].min(), 4), "| std =", round(hh["ratio"].std(), 4))

print("\n4. CHOC : normal vs choc")
print(tv.groupby("shock_label")[["rms_g", "peak_g", "crest"]].agg(["min", "max"]).round(4).T)

print("\n5. PANNES CAPTEUR")
sf = tv[tv["regime"] == "sensor_fault"]
print("crack_mm in {0,12} :", float(sf["crack_mm"].isin([0.0, 12.0]).mean()))
print("f_hz en panne min/max :", sf["f_hz"].min(), sf["f_hz"].max())