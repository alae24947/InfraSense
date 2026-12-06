"""Inspection de dataset_v0.csv : qualité, équilibre des classes, fuite de données.

Aucune modélisation ici : on regarde seulement ce que contiennent les données.
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # pas de fenêtre graphique : on sauvegarde en PNG
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

# Chemins (ce fichier est dans 02_Code_Source/ia/notebooks/)
ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "04_Donnees" / "dataset_v0.csv"
FIG_DIR = ROOT / "02_Code_Source" / "ia" / "evaluation" / "figures"
FIG_DIR.mkdir(parents=True, exist_ok=True)

EXPECTED_COLS = [
    "seq_id", "bldg", "ts_ms", "t_c", "rh", "crack_mm", "rms_g", "peak_g",
    "crest", "f_hz", "f_healthy_hz", "regime", "shock_label", "state_label", "split",
]

df = pd.read_csv(DATA)

print("=" * 60)
print("1. STRUCTURE")
print("=" * 60)
print("Forme :", df.shape)
missing = set(EXPECTED_COLS) - set(df.columns)
extra = set(df.columns) - set(EXPECTED_COLS)
print("Colonnes manquantes vs contrat :", missing or "aucune")
print("Colonnes en plus               :", extra or "aucune")
print("Valeurs manquantes total       :", int(df.isna().sum().sum()))

print("\n" + "=" * 60)
print("2. ÉQUILIBRE DES CLASSES")
print("=" * 60)
print("\nregime :\n", df["regime"].value_counts())
print("\nstate_label (0=Normal, 1=Surveillance, 2=Danger) :\n",
      df["state_label"].value_counts().sort_index())
print("\nshock_label :\n", df["shock_label"].value_counts().sort_index())

print("\n" + "=" * 60)
print("3. DÉCOUPAGE (split)")
print("=" * 60)
print(df["split"].value_counts())
print("\nSéquences par split :\n", df.groupby("split")["seq_id"].nunique())
print("\nState_label par split :\n", pd.crosstab(df["split"], df["state_label"]))
print("\nShock_label par split :\n", pd.crosstab(df["split"], df["shock_label"]))
print("\nRégime par split :\n", pd.crosstab(df["split"], df["regime"]))

print("\n" + "=" * 60)
print("4. CONTRÔLES ANTI-FUITE")
print("=" * 60)
n_split_per_seq = df.groupby("seq_id")["split"].nunique()
leak = n_split_per_seq[n_split_per_seq > 1]
print("Séquences présentes dans plusieurs splits :",
      "AUCUNE (OK)" if leak.empty else f"{len(leak)} -> PROBLÈME : {leak.index.tolist()}")

n_bldg_per_seq = df.groupby("seq_id")["bldg"].nunique()
print("Séquences mélangeant plusieurs bâtiments :",
      "AUCUNE (OK)" if (n_bldg_per_seq <= 1).all() else "PROBLÈME")

monotonic = df.groupby("seq_id")["ts_ms"].apply(lambda s: s.is_monotonic_increasing)
print("Horodatages croissants dans chaque séquence :",
      "OUI (OK)" if monotonic.all() else "NON -> PROBLÈME")

print("\nPlage temporelle par split (ts_ms min / max) :")
print(df.groupby("split")["ts_ms"].agg(["min", "max"]))

print("\n" + "=" * 60)
print("5. COHÉRENCE DES VARIABLES")
print("=" * 60)
crest_calc = df["peak_g"] / df["rms_g"].replace(0, np.nan)
print("Écart max |crest - peak_g/rms_g| :", float((df["crest"] - crest_calc).abs().max()))
print("\nStatistiques descriptives :\n", df.describe().T[["min", "mean", "max"]])

print("\n" + "=" * 60)
print("6. RELATION TEMPÉRATURE / FRÉQUENCE (régime 'healthy', split train)")
print("=" * 60)
h = df[(df["regime"] == "healthy") & (df["split"] == "train")]
if len(h) >= 10:
    corr = h[["t_c", "f_hz", "f_healthy_hz"]].corr()
    print(corr)
    slope, intercept = np.polyfit(h["t_c"], h["f_hz"], 1)
    print(f"\nDroite f_hz = {slope:.5f} * t_c + {intercept:.4f}  (n={len(h)})")
else:
    print("Pas assez de lignes 'healthy' en train pour estimer la relation.")

# --- Figures ---
fig, ax = plt.subplots(figsize=(7, 5))
for reg, sub in df.groupby("regime"):
    ax.scatter(sub["t_c"], sub["f_hz"], s=10, alpha=0.6, label=reg)
ax.set_xlabel("Température (°C)")
ax.set_ylabel("Fréquence f_hz (Hz)")
ax.set_title("Fréquence observée vs température, par régime")
ax.legend()
fig.tight_layout()
fig.savefig(FIG_DIR / "01_freq_vs_temp.png", dpi=150)
plt.close(fig)

fig, axes = plt.subplots(1, 2, figsize=(10, 4))
df["state_label"].value_counts().sort_index().plot.bar(ax=axes[0], title="state_label")
df["regime"].value_counts().plot.bar(ax=axes[1], title="regime")
fig.tight_layout()
fig.savefig(FIG_DIR / "02_class_balance.png", dpi=150)
plt.close(fig)

print("\nFigures enregistrées dans :", FIG_DIR)