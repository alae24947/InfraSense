"""MAR-2 / étape H1 : la compensation en température réduit-elle les FAUSSES ALARMES ? (mesure telle que formulée dans H1)

Lancement (depuis 02_Code_Source, venv actif) :
    python ia/evaluation/study_h1_compensation.py
Fausse alarme = part des fenêtres d'état réel Normal (et utilisables) classées Surveillance ou Danger.
Trois détecteurs (règle fixe A, règle réglée B, régression logistique multi-échelle D) sont évalués AVEC et SANS
compensation, avec les mêmes plis (CV par séquence, train+val). Test jamais lu.
Deux niveaux de preuve :  (1) par pli : moyenne, écart-type, différence appariée ;
                          (2) par séquence (prédictions hors-pli) : test de Wilcoxon apparié.
Partie 3 : taille de l'effet de la température dans le dataset, comparée au bruit (évaluation seulement).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import wilcoxon
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.anomaly_detection.inference import check_validity  # noqa: E402
from fog.temperature_compensation.compensation import TemperatureCompensator  # noqa: E402
from ia.datasets.loader import load_dataset, sha256_short  # noqa: E402
from ia.evaluation.fog_metrics import evaluate_states  # noqa: E402
from ia.evaluation.study_fog_final import (MULTI_COLS, multiscale_features, states_from_ratio_custom,  # noqa: E402
                                           tune_thresholds)
from ia.evaluation.study_window_k import N_FOLDS, assign_folds, states_from_ratio  # noqa: E402

DEFAULT_DATA = ROOT / "04_Donnees" / "dataset_v1.csv"
OUT = ROOT / "02_Code_Source" / "ia" / "evaluation" / "results" / "h1_compensation.json"
DETECTORS = ("A_regle_fixe", "B_regle_reglee", "D_logreg_multi")
MODES = ("avec", "sans")
MIN_NORMAL_ROWS = 10


def per_sequence_false_alarm(df: pd.DataFrame, pred: np.ndarray, valid: np.ndarray) -> pd.Series:
    """Taux de fausses alarmes de chaque séquence (lignes d'état réel 0 utilisables, prédites hors-pli)."""
    m = valid & (df["state_label"].to_numpy() == 0) & np.isfinite(pred)
    s = pd.DataFrame({"seq_id": df["seq_id"].to_numpy()[m], "fa": (pred[m] > 0).astype(float)})
    g = s.groupby("seq_id")["fa"]
    return g.mean()[g.size() >= MIN_NORMAL_ROWS]


def run(df: pd.DataFrame, folds: dict) -> dict:
    df = df.copy()
    df["usable"] = np.array([check_validity(r.t_c, r.f_hz, r.crack_mm, r.rms_g, r.peak_g, r.crest) is None
                             for r in df.itertuples()])
    df["fold"] = df["seq_id"].map(folds)
    y = df["state_label"].to_numpy()
    usable = df["usable"].to_numpy()
    fold_m = {(d, m): [] for d in DETECTORS for m in MODES}
    oof = {(d, m): np.full(len(df), np.nan) for d in DETECTORS for m in MODES}

    for f in range(N_FOLDS):
        tr_rows = df[(df["fold"] != f) & (df["regime"] == "healthy") & df["usable"]]
        comp = TemperatureCompensator.fit(tr_rows["t_c"], tr_rows["f_hz"], tr_rows["bldg"], robust=True, clip_sigma=3.0)
        med = tr_rows.groupby("bldg")["f_hz"].median()
        f_exp = {"avec": np.array([comp.coefs[b].expected(t) for b, t in zip(df["bldg"], df["t_c"])]),
                 "sans": df["bldg"].map(med).to_numpy()}
        tr = ((df["fold"] != f) & df["usable"]).to_numpy()
        te = ((df["fold"] == f) & df["usable"]).to_numpy()
        for mode in MODES:
            X = multiscale_features(df, f_exp[mode])
            r12 = X["ratio_med12"].to_numpy()
            s, d = tune_thresholds(r12[tr], y[tr])
            model = make_pipeline(StandardScaler(), LogisticRegression(C=10, class_weight="balanced", max_iter=3000))
            model.fit(X.loc[tr, MULTI_COLS].to_numpy(), y[tr])
            preds = {"A_regle_fixe": states_from_ratio(r12[te]),
                     "B_regle_reglee": states_from_ratio_custom(r12[te], s, d),
                     "D_logreg_multi": model.predict(X.loc[te, MULTI_COLS].to_numpy())}
            for det, p in preds.items():
                fold_m[(det, mode)].append(evaluate_states(y[te], p))
                oof[(det, mode)][te] = p

    out = {"par_pli": {}, "par_sequence": {}}
    for det in DETECTORS:
        fa = {m: np.array([x["false_alarm_rate"] for x in fold_m[(det, m)]]) for m in MODES}
        f1 = {m: np.array([x["f1_macro"] for x in fold_m[(det, m)]]) for m in MODES}
        gain = fa["sans"] - fa["avec"]                      # > 0 : la compensation DIMINUE les fausses alarmes
        out["par_pli"][det] = {
            "fa_avec_mean": round(float(fa["avec"].mean()), 4), "fa_avec_std": round(float(fa["avec"].std(ddof=1)), 4),
            "fa_sans_mean": round(float(fa["sans"].mean()), 4), "fa_sans_std": round(float(fa["sans"].std(ddof=1)), 4),
            "gain_fa_mean": round(float(gain.mean()), 4), "gain_fa_std": round(float(gain.std(ddof=1)), 4),
            "plis_ou_la_compensation_aide": f"{int((gain > 0).sum())}/{N_FOLDS}",
            "f1_gain_mean": round(float((f1["avec"] - f1["sans"]).mean()), 4),
        }
        s_av = per_sequence_false_alarm(df, oof[(det, "avec")], usable)
        s_sa = per_sequence_false_alarm(df, oof[(det, "sans")], usable)
        idx = s_av.index.intersection(s_sa.index)
        dseq = (s_sa[idx] - s_av[idx]).to_numpy()
        nz = int((dseq != 0).sum())
        p = float(wilcoxon(dseq[dseq != 0], alternative="greater").pvalue) if nz >= 10 else float("nan")
        out["par_sequence"][det] = {
            "n_sequences": int(len(idx)), "n_sequences_avec_difference": nz,
            "fa_seq_avec_mean": round(float(s_av[idx].mean()), 4), "fa_seq_sans_mean": round(float(s_sa[idx].mean()), 4),
            "wilcoxon_p_unilateral": None if np.isnan(p) else round(p, 4),
        }

    # Partie 3 : taille de l'effet température vs bruit (la vraie fréquence saine sert à l'ÉVALUATION seulement)
    eff = {}
    for b, g in df[df["regime"] == "healthy"].groupby("bldg"):
        a, c = np.polyfit(g["t_c"], g["f_healthy_hz"], 1)
        t_lo, t_hi = g["t_c"].min(), g["t_c"].max()
        p2p = abs(a) * (t_hi - t_lo)
        eff[b] = {"pente_Hz_par_degC": round(float(a), 5), "pente_pct_par_degC": round(float(100 * a / g["f_healthy_hz"].mean()), 3),
                  "plage_T_degC": [round(float(t_lo), 1), round(float(t_hi), 1)],
                  "effet_total_Hz": round(float(p2p), 3), "effet_total_pct": round(float(100 * p2p / g["f_healthy_hz"].mean()), 2)}
    h = df[(df["regime"] == "healthy") & df["usable"]]
    r1 = (h["f_hz"] / h["f_healthy_hz"]).to_numpy()
    sig1 = 1.4826 * np.median(np.abs(r1 - np.median(r1)))
    X = multiscale_features(df, df["f_healthy_hz"].to_numpy())
    r12 = X.loc[h.index, "ratio_med12"].to_numpy()
    sig12 = 1.4826 * np.median(np.abs(r12 - np.median(r12)))
    out["effet_temperature"] = {"par_batiment": eff, "bruit_robuste_1_fenetre_pct": round(float(100 * sig1), 2),
                                "bruit_robuste_mediane12_pct": round(float(100 * sig12), 2)}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA)
    a = ap.parse_args()
    df = load_dataset(a.data)
    df = df[df["split"].isin(["train", "val"])].reset_index(drop=True)      # le test n'est PAS lu
    res = run(df, assign_folds(df))

    print(f"{a.data.name} sha256:{sha256_short(a.data)} | séquences train+val={df['seq_id'].nunique()} | plis={N_FOLDS}\n")
    print("1. FAUSSES ALARMES par pli (moyenne ± écart-type) ; gain = sans - avec (>0 : la compensation aide)")
    print(f"{'détecteur':<16} {'avec comp.':>16} {'sans comp.':>16} {'gain apparié':>18} {'plis où ça aide':>16} {'gain F1':>8}")
    for det, r in res["par_pli"].items():
        print(f"{det:<16} {r['fa_avec_mean']:>9.3f} ±{r['fa_avec_std']:.3f} {r['fa_sans_mean']:>9.3f} ±{r['fa_sans_std']:.3f} "
              f"{r['gain_fa_mean']:>+11.3f} ±{r['gain_fa_std']:.3f} {r['plis_ou_la_compensation_aide']:>16} {r['f1_gain_mean']:>+8.3f}")
    print("\n2. PAR SÉQUENCE (prédictions hors-pli), test de Wilcoxon apparié unilatéral (H : sans > avec)")
    for det, r in res["par_sequence"].items():
        print(f"  {det:<16} n={r['n_sequences']} (différence non nulle : {r['n_sequences_avec_difference']})  "
              f"FA moy. avec={r['fa_seq_avec_mean']:.3f} sans={r['fa_seq_sans_mean']:.3f}  p={r['wilcoxon_p_unilateral']}")
    print("\n3. TAILLE DE L'EFFET DE LA TEMPÉRATURE dans le dataset (évaluation seulement)")
    for b, e in res["effet_temperature"]["par_batiment"].items():
        print(f"  {b}: {e['pente_Hz_par_degC']} Hz/°C = {e['pente_pct_par_degC']} %/°C sur {e['plage_T_degC']} °C "
              f"-> effet total {e['effet_total_Hz']} Hz = {e['effet_total_pct']} %")
    print(f"  bruit robuste d'UNE fenêtre = {res['effet_temperature']['bruit_robuste_1_fenetre_pct']} % ; "
          f"après médiane de 12 = {res['effet_temperature']['bruit_robuste_mediane12_pct']} %")
    OUT.write_text(json.dumps({"label": "[M] CV par séquence train+val, test non lu", "data": f"{a.data.name} sha256:{sha256_short(a.data)}",
                               **res}, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\nÉcrit :", OUT)


if __name__ == "__main__":
    main()
