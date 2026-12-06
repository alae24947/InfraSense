"""MAR-6 / étape B2a : baseline à seuils vs modèles ML pour l'état du Fog, avec/sans crack_mm, avec/sans compensation.

Lancement (depuis 02_Code_Source, venv actif) :
    python ia/evaluation/study_fog_models.py
Protocole : validation croisée par SÉQUENCE (5 plis) sur train+val ; dans chaque pli, la compensation et les
modèles sont ajustés sur les séquences d'entraînement du pli seulement ; fenêtre de médiane k fixée (K_FOG) ;
seules les fenêtres jugées utilisables par les portes de validité du Fog sont évaluées ; le test n'est JAMAIS lu.
f_healthy_hz, d_true, regime et les labels ne sont jamais des entrées de modèle.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.anomaly_detection.inference import check_validity  # noqa: E402
from fog.temperature_compensation.compensation import TemperatureCompensator  # noqa: E402
from ia.datasets.loader import load_dataset, sha256_short  # noqa: E402
from ia.evaluation.fog_metrics import evaluate_states  # noqa: E402
from ia.evaluation.study_window_k import N_FOLDS, assign_folds, states_from_ratio  # noqa: E402

DEFAULT_DATA = ROOT / "04_Donnees" / "dataset_v1.csv"
OUT = ROOT / "02_Code_Source" / "ia" / "evaluation" / "results" / "fog_models_study.json"
K_FOG = 12   # choisi à l'étape B1 (provisoire)

FEATURE_SETS = {
    "freq":            ["ratio_med", "ratio_cur"],
    "freq+crack":      ["ratio_med", "ratio_cur", "crack_mm", "crack_med", "crack_rise"],
    "crack_seul":      ["crack_mm", "crack_med", "crack_rise"],
}
MODELS = {
    "logreg": lambda: make_pipeline(StandardScaler(), LogisticRegression(C=10, class_weight="balanced", max_iter=2000)),
    "arbre_d3": lambda: DecisionTreeClassifier(max_depth=3, min_samples_leaf=5, class_weight="balanced", random_state=0),
}


def build_features(df: pd.DataFrame, f_exp: np.ndarray, k: int = K_FOG) -> pd.DataFrame:
    """Indicateurs CAUSAUX sur les seules lignes utilisables (colonne `usable`). Lignes non utilisables : NaN."""
    out = pd.DataFrame(np.nan, index=df.index, columns=["ratio_med", "ratio_cur", "crack_mm", "crack_med", "crack_rise"])
    sub = df[df["usable"]].copy()
    sub["ratio_cur"] = sub["f_hz"].to_numpy() / f_exp[df["usable"].to_numpy()]
    g = sub.groupby("seq_id")
    sub["ratio_med"] = g["ratio_cur"].transform(lambda x: x.rolling(k, min_periods=1).median())
    sub["crack_med"] = g["crack_mm"].transform(lambda x: x.rolling(k, min_periods=1).median())
    sub["crack_rise"] = g["crack_mm"].transform(lambda x: x.rolling(k, min_periods=1).apply(lambda w: w[-1] - w[0], raw=True))
    for c in out.columns:
        out.loc[sub.index, c] = sub[c]
    return out


def run(df: pd.DataFrame, folds: Dict[int, int]) -> dict:
    df = df.copy()
    df["usable"] = np.array([check_validity(r.t_c, r.f_hz, r.crack_mm, r.rms_g, r.peak_g, r.crest) is None
                             for r in df.itertuples()])
    df["fold"] = df["seq_id"].map(folds)
    keys = ["regle_seuils|compensation", "regle_seuils|sans_comp"] + \
           [f"{m}|{fs}|{c}" for m in MODELS for fs in FEATURE_SETS for c in ("compensation", "sans_comp")]
    store = {k: [] for k in keys}

    for f in range(N_FOLDS):
        tr_rows = df[(df["fold"] != f) & (df["regime"] == "healthy") & df["usable"]]
        comp = TemperatureCompensator.fit(tr_rows["t_c"], tr_rows["f_hz"], tr_rows["bldg"], robust=True, clip_sigma=3.0)
        med = tr_rows.groupby("bldg")["f_hz"].median()
        f_exp_all = {"compensation": np.array([comp.coefs[b].expected(t) for b, t in zip(df["bldg"], df["t_c"])]),
                     "sans_comp": df["bldg"].map(med).to_numpy()}
        for cname, fe in f_exp_all.items():
            X = build_features(df, fe)
            tr = ((df["fold"] != f) & df["usable"]).to_numpy()
            te = ((df["fold"] == f) & df["usable"]).to_numpy()
            y = df["state_label"].to_numpy()
            store[f"regle_seuils|{cname}"].append(evaluate_states(y[te], states_from_ratio(X.loc[te, "ratio_med"].to_numpy())))
            for mname, make in MODELS.items():
                for fs, cols in FEATURE_SETS.items():
                    if cname == "sans_comp" and fs == "crack_seul":
                        # sans fréquence, la compensation n'intervient pas : même résultat, on évite le doublon
                        store[f"{mname}|{fs}|{cname}"].append(store[f"{mname}|{fs}|compensation"][-1])
                        continue
                    model = make().fit(X.loc[tr, cols].to_numpy(), y[tr])
                    store[f"{mname}|{fs}|{cname}"].append(evaluate_states(y[te], model.predict(X.loc[te, cols].to_numpy())))

    summary = {}
    for key, ms in store.items():
        summary[key] = {
            "f1_macro_mean": round(float(np.mean([m["f1_macro"] for m in ms])), 4),
            "f1_macro_std_over_folds": round(float(np.std([m["f1_macro"] for m in ms], ddof=1)), 4),
            "false_alarm_mean": round(float(np.mean([m["false_alarm_rate"] for m in ms])), 4),
            "danger_missed_mean": round(float(np.nanmean([m["danger_missed_rate"] for m in ms])), 4),
            "danger_as_normal_mean": round(float(np.nanmean([m["danger_as_normal_rate"] for m in ms])), 4),
        }
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA)
    a = ap.parse_args()
    df = load_dataset(a.data)
    df = df[df["split"].isin(["train", "val"])].reset_index(drop=True)   # le test n'est PAS lu
    summary = run(df, assign_folds(df))

    print(f"{a.data.name} sha256:{sha256_short(a.data)} | séquences train+val={df['seq_id'].nunique()} | plis={N_FOLDS} | k={K_FOG}")
    print(f"{'configuration':<38} {'F1 macro':>9} {'±plis':>7} {'fausses al.':>12} {'Danger manq.':>13} {'Danger->Normal':>15}")
    for key, r in summary.items():
        print(f"{key:<38} {r['f1_macro_mean']:>9.3f} {r['f1_macro_std_over_folds']:>7.3f} {r['false_alarm_mean']:>12.3f} "
              f"{r['danger_missed_mean']:>13.3f} {r['danger_as_normal_mean']:>15.3f}")
    OUT.write_text(json.dumps({"label": "[M] CV par séquence train+val, test non lu",
                               "data": f"{a.data.name} sha256:{sha256_short(a.data)}", "k": K_FOG, "results": summary},
                              indent=2, ensure_ascii=False), encoding="utf-8")
    print("Écrit :", OUT)


if __name__ == "__main__":
    main()
