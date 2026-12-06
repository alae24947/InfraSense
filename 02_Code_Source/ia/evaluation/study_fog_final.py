"""MAR-6 / étape B2b : comparaison ÉQUITABLE des finalistes pour l'état du Fog (validation croisée par séquence).

Lancement (depuis 02_Code_Source, venv actif) :
    python ia/evaluation/study_fog_final.py
Finalistes :
  A  règle à seuils FIXES (0,98 / 0,94)                         -> baseline de départ
  B  règle à seuils RÉGLÉS sur les plis d'entraînement (critère : F1 macro) -> baseline « juste »
  C  régression logistique, médiane k=12 seule                  -> modèle de B2a
  D  régression logistique multi-échelle (médianes 4, 12, 24 + tendance)
Dans chaque pli : compensation, seuils et modèles sont ajustés sur les séquences d'entraînement du pli
seulement. Le test n'est JAMAIS lu. Différences appariées par pli : D'un pli à l'autre, même découpage pour tous.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, Tuple

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.anomaly_detection.inference import check_validity  # noqa: E402
from fog.temperature_compensation.compensation import TemperatureCompensator  # noqa: E402
from ia.datasets.loader import load_dataset, sha256_short  # noqa: E402
from ia.evaluation.fog_metrics import evaluate_states  # noqa: E402
from ia.evaluation.study_fog_models import K_FOG  # noqa: E402
from ia.evaluation.study_window_k import N_FOLDS, assign_folds, states_from_ratio  # noqa: E402

DEFAULT_DATA = ROOT / "04_Donnees" / "dataset_v1.csv"
OUT = ROOT / "02_Code_Source" / "ia" / "evaluation" / "results" / "fog_final_study.json"
GRID_SURV = np.round(np.arange(0.960, 0.9951, 0.005), 3)
GRID_DANGER = np.round(np.arange(0.900, 0.9651, 0.005), 3)
MULTI_COLS = ["ratio_med4", "ratio_med12", "ratio_med24", "ratio_trend"]


def multiscale_features(df: pd.DataFrame, f_exp: np.ndarray) -> pd.DataFrame:
    """Médianes causales des k = 4, 12, 24 derniers ratios utilisables + tendance (med4 - med24)."""
    out = pd.DataFrame(np.nan, index=df.index, columns=MULTI_COLS)
    sub = df[df["usable"]].copy()
    sub["r"] = sub["f_hz"].to_numpy() / f_exp[df["usable"].to_numpy()]
    g = sub.groupby("seq_id")["r"]
    for k, col in ((4, "ratio_med4"), (K_FOG, "ratio_med12"), (24, "ratio_med24")):
        out.loc[sub.index, col] = g.transform(lambda x, k=k: x.rolling(k, min_periods=1).median())
    out["ratio_trend"] = out["ratio_med4"] - out["ratio_med24"]
    return out


def tune_thresholds(r_med: np.ndarray, y: np.ndarray) -> Tuple[float, float]:
    """Couple (seuil Surveillance, seuil Danger) qui maximise le F1 macro sur les lignes d'entraînement."""
    best, arg = -1.0, (0.98, 0.94)
    for s in GRID_SURV:
        for d in GRID_DANGER:
            if d >= s:
                continue
            f1 = evaluate_states(y, states_from_ratio_custom(r_med, s, d))["f1_macro"]
            if f1 > best:
                best, arg = f1, (float(s), float(d))
    return arg


def states_from_ratio_custom(r: np.ndarray, s: float, d: float) -> np.ndarray:
    return np.where(r <= d, 2, np.where(r <= s, 1, 0))


def run(df: pd.DataFrame, folds: Dict[int, int]) -> dict:
    df = df.copy()
    df["usable"] = np.array([check_validity(r.t_c, r.f_hz, r.crack_mm, r.rms_g, r.peak_g, r.crest) is None
                             for r in df.itertuples()])
    df["fold"] = df["seq_id"].map(folds)
    y = df["state_label"].to_numpy()
    per_fold = {k: [] for k in ("A_regle_fixe", "B_regle_reglee", "C_logreg_k12", "D_logreg_multi")}
    chosen = []

    for f in range(N_FOLDS):
        tr_rows = df[(df["fold"] != f) & (df["regime"] == "healthy") & df["usable"]]
        comp = TemperatureCompensator.fit(tr_rows["t_c"], tr_rows["f_hz"], tr_rows["bldg"], robust=True, clip_sigma=3.0)
        fe = np.array([comp.coefs[b].expected(t) for b, t in zip(df["bldg"], df["t_c"])])
        X = multiscale_features(df, fe)
        tr = ((df["fold"] != f) & df["usable"]).to_numpy()
        te = ((df["fold"] == f) & df["usable"]).to_numpy()
        r12 = X["ratio_med12"].to_numpy()

        per_fold["A_regle_fixe"].append(evaluate_states(y[te], states_from_ratio(r12[te])))
        s, d = tune_thresholds(r12[tr], y[tr])
        chosen.append({"pli": f, "seuil_surveillance": s, "seuil_danger": d})
        per_fold["B_regle_reglee"].append(evaluate_states(y[te], states_from_ratio_custom(r12[te], s, d)))
        for name, cols in (("C_logreg_k12", ["ratio_med12"]), ("D_logreg_multi", MULTI_COLS)):
            m = make_pipeline(StandardScaler(), LogisticRegression(C=10, class_weight="balanced", max_iter=3000))
            m.fit(X.loc[tr, cols].to_numpy(), y[tr])
            per_fold[name].append(evaluate_states(y[te], m.predict(X.loc[te, cols].to_numpy())))

    base = np.array([m["f1_macro"] for m in per_fold["A_regle_fixe"]])
    summary = {}
    for name, ms in per_fold.items():
        f1 = np.array([m["f1_macro"] for m in ms])
        diff = f1 - base
        summary[name] = {
            "f1_macro_mean": round(float(f1.mean()), 4),
            "f1_macro_std_over_folds": round(float(f1.std(ddof=1)), 4),
            "false_alarm_mean": round(float(np.mean([m["false_alarm_rate"] for m in ms])), 4),
            "danger_missed_mean": round(float(np.nanmean([m["danger_missed_rate"] for m in ms])), 4),
            "danger_as_normal_mean": round(float(np.nanmean([m["danger_as_normal_rate"] for m in ms])), 4),
            "f1_diff_vs_A_mean": round(float(diff.mean()), 4),
            "f1_diff_vs_A_folds_positive": f"{int((diff > 0).sum())}/{N_FOLDS}",
        }
    return {"summary": summary, "thresholds_chosen_per_fold": chosen}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA)
    a = ap.parse_args()
    df = load_dataset(a.data)
    df = df[df["split"].isin(["train", "val"])].reset_index(drop=True)   # le test n'est PAS lu
    res = run(df, assign_folds(df))

    print(f"{a.data.name} sha256:{sha256_short(a.data)} | séquences train+val={df['seq_id'].nunique()} | plis={N_FOLDS} | k={K_FOG}")
    print(f"{'finaliste':<18} {'F1 macro':>9} {'±plis':>7} {'fausses al.':>12} {'Danger manq.':>13} {'Danger->Normal':>15} {'Δ F1 vs A':>10} {'plis +':>7}")
    for name, r in res["summary"].items():
        print(f"{name:<18} {r['f1_macro_mean']:>9.3f} {r['f1_macro_std_over_folds']:>7.3f} {r['false_alarm_mean']:>12.3f} "
              f"{r['danger_missed_mean']:>13.3f} {r['danger_as_normal_mean']:>15.3f} {r['f1_diff_vs_A_mean']:>+10.3f} {r['f1_diff_vs_A_folds_positive']:>7}")
    print("\nSeuils réglés (B) par pli :")
    for c in res["thresholds_chosen_per_fold"]:
        print(f"  pli {c['pli']} : Surveillance <= {c['seuil_surveillance']}  Danger <= {c['seuil_danger']}")
    OUT.write_text(json.dumps({"label": "[M] CV par séquence train+val, test non lu", "data": f"{a.data.name} sha256:{sha256_short(a.data)}",
                               "k": K_FOG, **res}, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Écrit :", OUT)


if __name__ == "__main__":
    main()
