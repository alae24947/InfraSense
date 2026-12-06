"""MAR-2 (v1) : compensation en température ROBUSTE, comparée à l'ajustement classique.

Lancement (depuis 02_Code_Source, venv actif) :
    python ia/training/train_compensation_v1.py
Écrit le modèle dans fog/temperature_compensation/model/compensation_v1.json (le modèle par défaut
utilisé par infer() n'est PAS remplacé : on le fera à l'étape de ré-entraînement du Fog).

Protocole : entraînement sur les lignes saines du TRAIN ; évaluation sur les lignes saines de VAL ;
le test n'est pas lu. f_healthy_hz sert UNIQUEMENT à mesurer l'erreur (évaluation), jamais à ajuster.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.anomaly_detection.inference import check_validity  # noqa: E402
from fog.temperature_compensation.compensation import TemperatureCompensator, make_card  # noqa: E402
from ia.datasets.loader import load_dataset, sha256_short  # noqa: E402

DEFAULT_DATA = ROOT / "04_Donnees" / "dataset_v1.csv"
DEFAULT_OUT = ROOT / "02_Code_Source" / "fog" / "temperature_compensation" / "model" / "compensation_v1.json"


def healthy_rows(df, split):
    """Lignes saines d'un split : séquences sans dommage (régime healthy)."""
    if "regime" in df.columns:
        return ((df["split"] == split) & (df["regime"] == "healthy")).to_numpy()
    return ((df["split"] == split) & (df["state_label"] == 0) & ~df["oracle_flag"]).to_numpy()


def gate(df):
    """Portes de validité du déploiement : panne ou choc évident => fenêtre non utilisée."""
    return np.array([check_validity(r.t_c, r.f_hz, r.crack_mm, r.rms_g, r.peak_g, r.crest) is None
                     for r in df.itertuples()])


def evaluate(f_exp, d):
    """Métriques sur des lignes saines (val). f_exp : fréquence attendue prédite par le modèle."""
    ratio = d["f_hz"].to_numpy() / f_exp
    med = np.median(ratio)
    out = {"ratio_median": round(float(med), 4),
           "ratio_sigma_robust": round(float(1.4826 * np.median(np.abs(ratio - med))), 4),
           "part_ratio_hors_10pct": round(float(np.mean(np.abs(ratio - 1) > 0.10)), 4)}
    if "f_healthy_hz" in d.columns:      # vérité cachée : évaluation uniquement
        out["mae_hz_vs_vraie_freq_saine"] = round(float(np.mean(np.abs(f_exp - d["f_healthy_hz"].to_numpy()))), 4)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--clip", type=float, default=3.0, help="seuil d'écrêtage en dispersions robustes")
    a = ap.parse_args()

    df = load_dataset(a.data)
    df["gate_ok"] = gate(df)
    tr_all, va_all = healthy_rows(df, "train"), healthy_rows(df, "val")
    tr_g, va_g = tr_all & df["gate_ok"].to_numpy(), va_all & df["gate_ok"].to_numpy()
    print(f"{a.data.name} sha256:{sha256_short(a.data)}")
    print(f"Lignes saines : train={int(tr_all.sum())} (après portes {int(tr_g.sum())}), "
          f"val={int(va_all.sum())} (après portes {int(va_g.sum())})\n")

    variants = {
        "A. moindres carrés, sans portes": (tr_all, False),
        "B. moindres carrés + portes": (tr_g, False),
        "C. robuste (écrêtage) + portes": (tr_g, True),
    }
    val = df[va_g]
    models, rows = {}, {}
    for name, (mask, robust) in variants.items():
        m = TemperatureCompensator.fit(df.loc[mask, "t_c"], df.loc[mask, "f_hz"], df.loc[mask, "bldg"],
                                       robust=robust, clip_sigma=a.clip)
        models[name] = m
        f_exp = np.array([m.coefs[b].expected(t) for b, t in zip(val["bldg"], val["t_c"])])
        rows[name] = evaluate(f_exp, val)
        print(name)
        for b, c in m.coefs.items():
            print(f"   {b}: f = {c.slope_hz_per_c:.5f}*T + {c.intercept_hz:.4f}  (n={c.n_train}, "
                  f"rejetées={c.n_rejected}, R2={c.r2_train:.3f})")
        print("   val :", rows[name])

    # Référence « sans compensation » : fréquence médiane du train de chaque bâtiment (pente nulle).
    med = df[tr_g].groupby("bldg")["f_hz"].median()
    rows["D. sans compensation (médiane)"] = evaluate(val["bldg"].map(med).to_numpy(), val)
    print("D. sans compensation (médiane par bâtiment)\n   val :", rows["D. sans compensation (médiane)"])

    if "f_healthy_hz" in df.columns:
        print("\nPente de la VRAIE fréquence saine (évaluation seulement, jamais utilisée pour ajuster) :")
        for b, g in df[tr_all].groupby("bldg"):
            s, i = np.polyfit(g["t_c"], g["f_healthy_hz"], 1)
            print(f"   {b}: f_saine = {s:.5f}*T + {i:.4f}")

    final = models["C. robuste (écrêtage) + portes"]
    card = make_card(f"{a.data.name} sha256:{sha256_short(a.data)} (train, healthy, portes de validité, robuste)",
                     {"label": "[M] mesuré, split val, lignes saines", "val": rows})
    card["version"] = "fog-0.2.0-v1"
    card["type"] = "linear_regression_per_building_robust_clipping"
    final.card = card
    print("\nModèle écrit :", final.save(a.out))


if __name__ == "__main__":
    main()