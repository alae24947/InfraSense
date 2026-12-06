"""J2 (Maroua) : sélection du détecteur d'état du Fog sur dataset v1, puis évaluation UNIQUE sur val.

Lancement (depuis 02_Code_Source, venv actif) :
    python ia/evaluation/study_j2_selection.py
Protocole (plus strict que les études B1/B2, qui sélectionnaient en CV sur train+val) :
  1. SÉLECTION : validation croisée par SÉQUENCE (5 plis) sur le split TRAIN seul. Dans chaque pli,
     la compensation, les seuils, le C et le seuil de décision Danger sont ajustés sur les séquences
     d'entraînement du pli uniquement. Val et test ne sont pas lus.
  2. ÉVALUATION : modèles réajustés sur TRAIN, évalués UNE fois sur VAL (jamais utilisé pour choisir).
     Intervalles de confiance à 95 % par bootstrap sur les SÉQUENCES (les fenêtres d'une séquence ne
     sont pas indépendantes). Le split test n'est JAMAIS lu.
Les indicateurs sont calculés par le MÊME code que le service Fog (MultiScaleTracker / FeatureTracker).
f_healthy_hz, d_true, regime (sauf pour choisir les lignes saines du train) et les labels ne sont jamais des entrées.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Callable, Dict, List

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.anomaly_detection.features import FeatureTracker, MultiScaleTracker  # noqa: E402
from fog.anomaly_detection.inference import check_validity  # noqa: E402
from fog.temperature_compensation.compensation import TemperatureCompensator  # noqa: E402
from ia.datasets.loader import load_dataset, sha256_short  # noqa: E402
from ia.evaluation.fog_metrics import evaluate_states  # noqa: E402
from ia.evaluation.study_window_k import N_FOLDS, assign_folds, detection_delay  # noqa: E402

DEFAULT_DATA = ROOT / "04_Donnees" / "dataset_v1.csv"
OUT = ROOT / "02_Code_Source" / "ia" / "evaluation" / "results" / "j2_selection.json"
SEED = 0
MULTI = ["ratio_med4", "ratio_med12", "ratio_med24", "ratio_trend"]
LEGACY5 = ["ratio_med", "ratio_cur", "crack_mm", "crack_med", "crack_rise"]
TAU_GRID = np.round(np.arange(0.20, 0.701, 0.05), 2)
C_GRID = [0.1, 1.0, 10.0, 100.0]
GRID_SURV = np.round(np.arange(0.960, 0.9951, 0.005), 3)
GRID_DANGER = np.round(np.arange(0.900, 0.9651, 0.005), 3)


# --------------------------------------------------------------------------------------- briques
def usable_mask(df: pd.DataFrame) -> np.ndarray:
    return np.array([check_validity(r.t_c, r.f_hz, r.crack_mm, r.rms_g, r.peak_g, r.crest) is None
                     for r in df.itertuples()])


def fit_comp(df: pd.DataFrame, rows: np.ndarray) -> TemperatureCompensator:
    """Compensation robuste sur les lignes SAINES et utilisables des séquences données."""
    m = rows & (df["regime"] == "healthy").to_numpy() & df["usable"].to_numpy()
    return TemperatureCompensator.fit(df.loc[m, "t_c"], df.loc[m, "f_hz"], df.loc[m, "bldg"], robust=True, clip_sigma=3.0)


def features(df: pd.DataFrame, comp: TemperatureCompensator) -> pd.DataFrame:
    """Sur-ensemble d'indicateurs (multi-échelle v2 + 5 indicateurs historiques k=6)."""
    valid = df["usable"].to_numpy()
    X = MultiScaleTracker(comp).run_frame(df, valid)
    L = FeatureTracker(comp, window=6).run_frame(df, valid)
    for j, c in enumerate(LEGACY5):
        X[f"L_{c}"] = L[:, j]
    return X


def rule(r: np.ndarray, s: float = 0.98, d: float = 0.94, crack=None, cs=None, cd=None) -> np.ndarray:
    st = np.where(r <= d, 2, np.where(r <= s, 1, 0))
    if crack is not None:
        st = np.maximum(st, np.where(crack >= cd, 2, np.where(crack >= cs, 1, 0)))
    return st


def tune_rule(r: np.ndarray, y: np.ndarray):
    best, arg = -1.0, (0.98, 0.94)
    for s in GRID_SURV:
        for d in GRID_DANGER:
            if d < s:
                f1 = evaluate_states(y, rule(r, s, d))["f1_macro"]
                if f1 > best:
                    best, arg = f1, (float(s), float(d))
    return arg


def logreg(C: float = 10.0):
    return make_pipeline(StandardScaler(), LogisticRegression(C=C, class_weight="balanced", max_iter=5000))


def decide(p: np.ndarray, tau=None) -> np.ndarray:
    """argmax, ou Danger dès que P(Danger) >= tau (sinon argmax entre Normal et Surveillance)."""
    if tau is None:
        return p.argmax(axis=1)
    return np.where(p[:, 2] >= tau, 2, p[:, :2].argmax(axis=1))


def inner_oof_proba(X: np.ndarray, y: np.ndarray, seq: np.ndarray, C: float, n_inner: int = 4) -> np.ndarray:
    """Probabilités hors-pli INTERNES (par séquence) sur les données d'entraînement d'un pli."""
    tmp = pd.DataFrame({"seq_id": seq, "state_label": y})
    fo = assign_folds(tmp, n_inner)
    f = np.array([fo[s] for s in seq])
    P = np.zeros((len(y), 3))
    for k in range(n_inner):
        m = logreg(C).fit(X[f != k], y[f != k])
        P[f == k] = m.predict_proba(X[f == k])
    return P


def tune_tau(P: np.ndarray, y: np.ndarray) -> float:
    scores = [evaluate_states(y, decide(P, t))["f1_macro"] for t in TAU_GRID]
    return float(TAU_GRID[int(np.argmax(scores))])


def tune_C(X, y, seq) -> float:
    scores = [evaluate_states(y, inner_oof_proba(X, y, seq, C).argmax(axis=1))["f1_macro"] for C in C_GRID]
    return float(C_GRID[int(np.argmax(scores))])


def summarize(ms: List[dict], ref: List[dict] = None) -> dict:
    f1 = np.array([m["f1_macro"] for m in ms])
    out = {"f1_macro_mean": round(float(f1.mean()), 4), "f1_macro_std_over_folds": round(float(f1.std(ddof=1)), 4)}
    for k in ("false_alarm_rate", "danger_missed_rate", "danger_as_normal_rate"):
        out[k + "_mean"] = round(float(np.nanmean([m[k] for m in ms])), 4)
    out["danger_recall_mean"] = round(float(np.mean([m["per_class"]["Danger"]["recall"] for m in ms])), 4)
    if ref is not None:
        diff = f1 - np.array([m["f1_macro"] for m in ref])
        out["f1_diff_vs_R1_mean"] = round(float(diff.mean()), 4)
        out["folds_better_than_R1"] = f"{int((diff > 0).sum())}/{len(diff)}"
    return out


# ------------------------------------------------------------------------- candidats (fit -> prédiction)
def candidates(Xtr, ytr, seqtr):
    """Chaque candidat : fonction (Xte DataFrame) -> états. Tout est appris sur (Xtr, ytr) uniquement."""
    out: Dict[str, Callable] = {}
    info: Dict[str, object] = {}
    out["R0_regle_v0_k6_crack"] = lambda X: rule(X["L_ratio_med"].to_numpy(), crack=X["crack_mm"].to_numpy(), cs=0.37, cd=0.65)
    out["R1_regle_fixe_k12"] = lambda X: rule(X["ratio_med12"].to_numpy())
    s, d = tune_rule(Xtr["ratio_med12"].to_numpy(), ytr)
    info["R2_seuils"] = [s, d]
    out["R2_regle_reglee_k12"] = lambda X, s=s, d=d: rule(X["ratio_med12"].to_numpy(), s, d)

    for name, cols in (("L0_logreg_5feat_v0_reappris", [f"L_{c}" for c in LEGACY5]),
                       ("L1_logreg_multi", MULTI),
                       ("L2_logreg_multi+cur", MULTI + ["ratio_cur"]),
                       ("L3_logreg_multi+crack", MULTI + ["crack_med12", "crack_rise12"])):
        m = logreg(10.0).fit(Xtr[cols].to_numpy(), ytr)
        out[name] = lambda X, m=m, cols=cols: m.predict(X[cols].to_numpy())

    # Option sécurité : état = max(LR multi-échelle, règle réglée) -> une alerte de l'un des deux suffit.
    out["F1_max_L1_R2"] = lambda X, f1=out["L1_logreg_multi"], f2=out["R2_regle_reglee_k12"]: np.maximum(f1(X), f2(X))

    A = Xtr[MULTI].to_numpy()
    C = tune_C(A, ytr, seqtr)
    tau = tune_tau(inner_oof_proba(A, ytr, seqtr, C), ytr)
    info["L4_C"], info["L4_tau"] = C, tau
    m = logreg(C).fit(A, ytr)
    out["L4_logreg_multi_C_tau_regles"] = lambda X, m=m, tau=tau: decide(m.predict_proba(X[MULTI].to_numpy()), tau)
    return out, info


# ------------------------------------------------------------------------------------------ étapes
def selection_cv(df: pd.DataFrame) -> dict:
    tr_df = df[df["split"] == "train"].reset_index(drop=True)
    folds = assign_folds(tr_df)
    fold = tr_df["seq_id"].map(folds).to_numpy()
    y = tr_df["state_label"].to_numpy()
    store: Dict[str, list] = {}
    infos, c_sens = [], {str(c): [] for c in C_GRID}
    for f in range(N_FOLDS):
        comp = fit_comp(tr_df, fold != f)
        X = features(tr_df, comp)
        tr = (fold != f) & tr_df["usable"].to_numpy()
        te = (fold == f) & tr_df["usable"].to_numpy()
        cands, info = candidates(X[tr], y[tr], tr_df["seq_id"].to_numpy()[tr])
        infos.append({"pli": f, **info})
        for name, fn in cands.items():
            store.setdefault(name, []).append(evaluate_states(y[te], fn(X[te])))
        for c in C_GRID:   # sensibilité au C (régression logistique multi-échelle, argmax)
            m = logreg(c).fit(X.loc[tr, MULTI].to_numpy(), y[tr])
            c_sens[str(c)].append(evaluate_states(y[te], m.predict(X.loc[te, MULTI].to_numpy()))["f1_macro"])
    ref = store["R1_regle_fixe_k12"]
    return {"n_sequences_train": int(tr_df["seq_id"].nunique()),
            "summary": {k: summarize(v, ref) for k, v in store.items()},
            "tuned_per_fold": infos,
            "C_sensitivity_f1_macro_mean": {c: round(float(np.mean(v)), 4) for c, v in c_sens.items()}}


def bootstrap_ci(df_eval: pd.DataFrame, preds: Dict[str, np.ndarray], n: int = 2000) -> dict:
    """IC 95 % par bootstrap sur les séquences, et différences appariées entre détecteurs."""
    rng = np.random.default_rng(SEED)
    seqs = df_eval["seq_id"].to_numpy()
    useq = np.unique(seqs)
    idx_by = {s: np.where(seqs == s)[0] for s in useq}
    y = df_eval["state_label"].to_numpy()
    keys = ("f1_macro", "false_alarm_rate", "danger_missed_rate")
    samples = {p: {k: [] for k in keys} for p in preds}
    for _ in range(n):
        pick = rng.choice(useq, size=len(useq), replace=True)
        idx = np.concatenate([idx_by[s] for s in pick])
        if not (y[idx] == 2).any():
            continue
        for p, pr in preds.items():
            m = evaluate_states(y[idx], pr[idx])
            for k in keys:
                samples[p][k].append(m[k])
    out = {}
    for p in preds:
        out[p] = {k: [round(float(np.percentile(v, 2.5)), 4), round(float(np.percentile(v, 97.5)), 4)]
                  for k, v in samples[p].items()}
    return out, samples


def holdout_val(df: pd.DataFrame, before: Dict[str, np.ndarray]) -> dict:
    tr_mask = (df["split"] == "train").to_numpy()
    comp = fit_comp(df, tr_mask)
    X = features(df, comp)
    y = df["state_label"].to_numpy()
    tr = tr_mask & df["usable"].to_numpy()
    va = (df["split"] == "val").to_numpy() & df["usable"].to_numpy()
    cands, info = candidates(X[tr], y[tr], df["seq_id"].to_numpy()[tr])
    preds = {"AVANT_LR_livree_v0": before["advanced"][va], "AVANT_baseline_livree_v0": before["baseline"][va]}
    for name in ("R1_regle_fixe_k12", "R2_regle_reglee_k12", "L1_logreg_multi", "L4_logreg_multi_C_tau_regles", "F1_max_L1_R2"):
        preds[name] = cands[name](X[va])
    dval = df[va].reset_index(drop=True)
    res = {p: evaluate_states(dval["state_label"], pr) for p, pr in preds.items()}
    for p, pr in preds.items():   # retards de détection (lignes de 10 min)
        full = np.zeros(len(df), dtype=int)
        full[va] = pr
        dsub = df[(df["split"] == "val")].reset_index(drop=True)
        pv = full[(df["split"] == "val").to_numpy()]
        keep = dsub["usable"].to_numpy()
        d1, d2 = np.array(detection_delay(dsub, pv, keep, 1)), np.array(detection_delay(dsub, pv, keep, 2))
        res[p]["delay_surv_rows_median"] = None if np.isnan(d1).all() else float(np.nanmedian(d1))
        res[p]["delay_danger_rows_median"] = None if np.isnan(d2).all() else float(np.nanmedian(d2))
        res[p]["danger_never_detected"] = f"{int(np.isnan(d2).sum())}/{len(d2)}"
    ci, samples = bootstrap_ci(dval, preds)
    paired = {}
    for p in preds:
        if p.startswith("AVANT_LR"):
            continue
        a = np.array(samples[p]["f1_macro"]); b = np.array(samples["AVANT_LR_livree_v0"]["f1_macro"])
        dm = np.array(samples[p]["danger_missed_rate"]) - np.array(samples["AVANT_LR_livree_v0"]["danger_missed_rate"])
        paired[p] = {"delta_f1_vs_avant_IC95": [round(float(np.percentile(a - b, 2.5)), 4), round(float(np.percentile(a - b, 97.5)), 4)],
                     "delta_danger_manque_vs_avant_IC95": [round(float(np.percentile(dm, 2.5)), 4), round(float(np.percentile(dm, 97.5)), 4)]}
    return {"tuned_on_train": info, "n_val_sequences": int(dval["seq_id"].nunique()),
            "n_val_damage_sequences": int(dval.groupby("seq_id")["state_label"].max().gt(0).sum()),
            "metrics": res, "bootstrap_ci95_by_sequence": ci, "paired_vs_avant": paired}


def shipped_v0_predictions(df: pd.DataFrame) -> Dict[str, np.ndarray]:
    """Ce que faisait le infer() livré AVANT J2 (modèles v0), rejoué message par message."""
    from fog.anomaly_detection.advanced import DriftModel, V0_MODEL_PATH
    from fog.anomaly_detection.baseline import V0_THRESHOLDS_PATH, load_thresholds
    from fog.anomaly_detection.inference import FogInference
    from fog.temperature_compensation.compensation import V0_MODEL_PATH as COMP_V0
    eng = FogInference(compensator=TemperatureCompensator.load(COMP_V0), model=DriftModel.load(V0_MODEL_PATH),
                       thresholds=load_thresholds(V0_THRESHOLDS_PATH))
    adv, base = np.zeros(len(df), int), np.zeros(len(df), int)
    for _, g in df.groupby("seq_id", sort=False):
        for r in g.sort_values("ts_ms").itertuples():
            o = eng.infer(int(r.seq_id), r.bldg, r.t_c, r.f_hz, r.crack_mm, rms_g=r.rms_g, peak_g=r.peak_g, crest=r.crest)
            adv[r.Index], base[r.Index] = o["state"], o["baseline_state"]
    return {"advanced": adv, "baseline": base}


def fmt(name: str, r: dict) -> str:
    return (f"{name:<32} {r['f1_macro_mean']:>7.3f} {r['f1_macro_std_over_folds']:>6.3f} {r['false_alarm_rate_mean']:>8.3f} "
            f"{r['danger_missed_rate_mean']:>9.3f} {r['danger_as_normal_rate_mean']:>8.3f} {r.get('f1_diff_vs_R1_mean', 0):>+8.3f} "
            f"{r.get('folds_better_than_R1', ''):>6}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA)
    ap.add_argument("--out", type=Path, default=OUT, help="fichier JSON de résultats")
    a = ap.parse_args()
    df = load_dataset(a.data)
    df = df[df["split"].isin(["train", "val"])].reset_index(drop=True)      # le test n'est PAS lu
    df["usable"] = usable_mask(df)

    sel = selection_cv(df)
    print(f"{a.data.name} sha256:{sha256_short(a.data)} | test non lu\n")
    print(f"1. SÉLECTION : CV par séquence sur TRAIN seul ({sel['n_sequences_train']} séquences, {N_FOLDS} plis)")
    print(f"{'candidat':<32} {'F1 mac':>7} {'±plis':>6} {'fauss.al':>8} {'Dang.manq':>9} {'D->N':>8} {'ΔF1/R1':>8} {'plis+':>6}")
    for k, r in sel["summary"].items():
        print(fmt(k, r))
    print("   réglages par pli :", json.dumps(sel["tuned_per_fold"], ensure_ascii=False))
    print("   sensibilité au C (L1, F1 macro moyen) :", sel["C_sensitivity_f1_macro_mean"])

    before = shipped_v0_predictions(df)
    ho = holdout_val(df, before)
    print(f"\n2. ÉVALUATION UNIQUE SUR VAL ({ho['n_val_sequences']} séquences dont {ho['n_val_damage_sequences']} avec dommage), "
          f"modèles appris sur train ; réglages : {ho['tuned_on_train']}")
    print(f"{'détecteur':<32} {'F1 mac':>7} {'IC95':>15} {'fauss.al':>8} {'Dang.manq':>9} {'IC95':>15} {'D->N':>6} {'ret.D':>6} {'D jamais':>8}")
    for p, r in ho["metrics"].items():
        ci = ho["bootstrap_ci95_by_sequence"][p]
        print(f"{p:<32} {r['f1_macro']:>7.3f} {str(ci['f1_macro']):>15} {r['false_alarm_rate']:>8.3f} {r['danger_missed_rate']:>9.3f} "
              f"{str(ci['danger_missed_rate']):>15} {r['danger_as_normal_rate']:>6.3f} {str(r['delay_danger_rows_median']):>6} {r['danger_never_detected']:>8}")
    print("   différences appariées vs AVANT (bootstrap par séquence) :")
    for p, d in ho["paired_vs_avant"].items():
        print(f"     {p:<32} ΔF1 IC95={d['delta_f1_vs_avant_IC95']}  ΔDanger manqué IC95={d['delta_danger_manque_vs_avant_IC95']}")
    a.out.write_text(json.dumps({"label": "[M] sélection CV par séquence sur train ; évaluation unique sur val ; test non lu",
                               "data": f"{a.data.name} sha256:{sha256_short(a.data)}", "selection_cv_train": sel,
                               "holdout_val": ho}, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\nÉcrit :", a.out)


if __name__ == "__main__":
    main()
