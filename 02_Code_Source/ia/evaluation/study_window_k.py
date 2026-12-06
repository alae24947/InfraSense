"""MAR-6 / étape B1 : quelle taille k pour la médiane glissante du Fog ? et la compensation sert-elle (H1) ?

Lancement (depuis 02_Code_Source, venv actif) :
    python ia/evaluation/study_window_k.py
Aucun modèle de ML ici : seulement une médiane glissante CAUSALE du ratio f_hz / f_attendue et deux
seuils FIXES issus de la physique (Surveillance : ratio <= 0,98 ; Danger : ratio <= 0,94, c.-à-d. d >= 2 % / 6 %).
Protocole : validation croisée par SÉQUENCE sur train+val ; la compensation est réajustée dans chaque pli
sur les séquences d'entraînement du pli seulement ; le split test n'est JAMAIS lu.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.anomaly_detection.inference import check_validity  # noqa: E402
from fog.temperature_compensation.compensation import TemperatureCompensator  # noqa: E402
from ia.datasets.loader import load_dataset, sha256_short  # noqa: E402
from ia.evaluation.fog_metrics import evaluate_states  # noqa: E402

DEFAULT_DATA = ROOT / "04_Donnees" / "dataset_v1.csv"
OUT = ROOT / "02_Code_Source" / "ia" / "evaluation" / "results" / "window_k_study.json"
RATIO_SURV, RATIO_DANGER = 0.98, 0.94          # d = 2 % et 6 % (règle d'Alae)
K_LIST = [1, 3, 6, 9, 12, 18, 24, 36]
N_FOLDS = 5


def assign_folds(df: pd.DataFrame, n_folds: int = N_FOLDS) -> Dict[int, int]:
    """seq_id -> pli. Les séquences à dommage sont réparties à part pour que chaque pli en contienne."""
    seq = df.groupby("seq_id").agg(dmg=("state_label", "max")).reset_index().sort_values("seq_id")
    folds: Dict[int, int] = {}
    for _, grp in seq.groupby(seq["dmg"] > 0):
        for i, sid in enumerate(grp["seq_id"].tolist()):
            folds[int(sid)] = i % n_folds
    return folds


def causal_median(df: pd.DataFrame, values: np.ndarray, usable: np.ndarray, k: int) -> np.ndarray:
    """Médiane des k dernières valeurs UTILISABLES de la même séquence (NaN si aucune encore)."""
    s = pd.Series(np.where(usable, values, np.nan), index=df.index)
    return s.groupby(df["seq_id"]).transform(lambda x: x.rolling(k, min_periods=1).median()).to_numpy()


def states_from_ratio(r: np.ndarray) -> np.ndarray:
    return np.where(r <= RATIO_DANGER, 2, np.where(r <= RATIO_SURV, 1, 0))


def detection_delay(df: pd.DataFrame, pred: np.ndarray, usable: np.ndarray, level: int) -> List[float]:
    """Pour chaque séquence à dommage : (1re alerte >= level À PARTIR du vrai début) - (vrai début), en lignes (10 min).

    Les alertes AVANT le vrai début sont des fausses alarmes : elles sont déjà comptées ailleurs, pas ici.
    """
    out = []
    pos = df.groupby("seq_id").cumcount().to_numpy()
    for sid, idx in df.groupby("seq_id").indices.items():
        y = df["state_label"].to_numpy()[idx]
        if y.max() < level:
            continue
        true_first = pos[idx][np.argmax(y >= level)]
        p = np.where(usable[idx], pred[idx], 0)
        hit = np.where((p >= level) & (pos[idx] >= true_first))[0]
        out.append(float(pos[idx][hit[0]] - true_first) if len(hit) else np.nan)
    return out


def run(df: pd.DataFrame, folds: Dict[int, int]) -> dict:
    df = df.copy()
    df["usable"] = np.array([check_validity(r.t_c, r.f_hz, r.crack_mm, r.rms_g, r.peak_g, r.crest) is None
                             for r in df.itertuples()])
    df["fold"] = df["seq_id"].map(folds)
    res: Dict[str, Dict[int, list]] = {m: {k: [] for k in K_LIST} for m in ("avec_compensation", "sans_compensation")}
    delays: Dict[str, Dict[int, dict]] = {m: {k: {1: [], 2: []} for k in K_LIST} for m in res}

    for f in range(N_FOLDS):
        te = df[df["fold"] == f].reset_index(drop=True)
        tr = df[(df["fold"] != f) & (df["regime"] == "healthy") & df["usable"]]
        comp = TemperatureCompensator.fit(tr["t_c"], tr["f_hz"], tr["bldg"], robust=True, clip_sigma=3.0)
        med = tr.groupby("bldg")["f_hz"].median()
        f_exp = {"avec_compensation": np.array([comp.coefs[b].expected(t) for b, t in zip(te["bldg"], te["t_c"])]),
                 "sans_compensation": te["bldg"].map(med).to_numpy()}
        for mode, fe in f_exp.items():
            ratio = te["f_hz"].to_numpy() / fe
            for k in K_LIST:
                r_med = causal_median(te, ratio, te["usable"].to_numpy(), k)
                keep = te["usable"].to_numpy() & np.isfinite(r_med)
                pred = states_from_ratio(np.where(np.isfinite(r_med), r_med, 1.0))
                m = evaluate_states(te.loc[keep, "state_label"], pred[keep])
                res[mode][k].append(m)
                for lvl in (1, 2):
                    delays[mode][k][lvl] += detection_delay(te, pred, keep, lvl)

    summary = {}
    for mode in res:
        summary[mode] = {}
        for k in K_LIST:
            ms = res[mode][k]
            d1, d2 = np.array(delays[mode][k][1]), np.array(delays[mode][k][2])
            summary[mode][str(k)] = {
                "f1_macro_mean": round(float(np.mean([m["f1_macro"] for m in ms])), 4),
                "f1_macro_std_over_folds": round(float(np.std([m["f1_macro"] for m in ms], ddof=1)), 4),
                "false_alarm_mean": round(float(np.mean([m["false_alarm_rate"] for m in ms])), 4),
                "danger_missed_mean": round(float(np.nanmean([m["danger_missed_rate"] for m in ms])), 4),
                "delay_surv_rows_median": None if np.isnan(d1).all() else round(float(np.nanmedian(d1)), 1),
                "delay_danger_rows_median": None if np.isnan(d2).all() else round(float(np.nanmedian(d2)), 1),
                "never_detected_danger": int(np.isnan(d2).sum()),
                "n_damage_sequences": int(len(d2)),
            }
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA)
    a = ap.parse_args()
    df = load_dataset(a.data)
    df = df[df["split"].isin(["train", "val"])].reset_index(drop=True)   # le test n'est PAS lu
    folds = assign_folds(df)
    summary = run(df, folds)

    print(f"{a.data.name} sha256:{sha256_short(a.data)} | séquences train+val={df['seq_id'].nunique()} | plis={N_FOLDS}")
    print("1 ligne = 10 min. Retard = lignes entre le vrai début de l'état et la 1re alerte qui suit (toujours >= 0).\n")
    for mode, tab in summary.items():
        print(f"== {mode} ==")
        print(f"{'k':>3} {'F1 macro':>9} {'±plis':>7} {'fausses al.':>12} {'Danger manq.':>13} {'retard Surv':>12} {'retard Danger':>14} {'Danger jamais vu':>17}")
        for k, r in tab.items():
            print(f"{k:>3} {r['f1_macro_mean']:>9.3f} {r['f1_macro_std_over_folds']:>7.3f} {r['false_alarm_mean']:>12.3f} "
                  f"{r['danger_missed_mean']:>13.3f} {str(r['delay_surv_rows_median']):>12} {str(r['delay_danger_rows_median']):>14} "
                  f"{r['never_detected_danger']:>10}/{r['n_damage_sequences']}")
        print()
    OUT.write_text(json.dumps({"label": "[M] CV par séquence train+val, règle fixe ratio<=0.98/0.94, test non lu",
                               "data": f"{a.data.name} sha256:{sha256_short(a.data)}", "k_list": K_LIST,
                               "results": summary}, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Écrit :", OUT)


if __name__ == "__main__":
    main()
