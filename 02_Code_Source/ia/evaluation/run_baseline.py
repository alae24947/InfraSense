"""MAR-6 : évalue la baseline Fog sur train et val. Le split TEST n'est jamais lu ici.

Lancement (depuis 02_Code_Source) :
    .venv/bin/python ia/evaluation/run_baseline.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.anomaly_detection.baseline import V0_THRESHOLDS_PATH, BaselineDetector, load_thresholds  # noqa: E402
from fog.temperature_compensation import V0_MODEL_PATH as COMP_V0_PATH, TemperatureCompensator  # noqa: E402
from ia.evaluation.fog_metrics import evaluate_states  # noqa: E402

DATA = ROOT / "04_Donnees" / "dataset_v0.csv"
OUT = ROOT / "02_Code_Source" / "ia" / "evaluation" / "results" / "baseline_val.json"
INVALID_REGIMES = ["shock", "sensor_fault"]  # f_hz / crack_mm non fiables : état non évalué


def main() -> None:
    df = pd.read_csv(DATA)
    df = df[df["split"].isin(["train", "val"])].reset_index(drop=True)  # TEST EXCLU
    valid = ~df["regime"].isin(INVALID_REGIMES)
    det = BaselineDetector(TemperatureCompensator.load(COMP_V0_PATH), load_thresholds(V0_THRESHOLDS_PATH))   # reproduction v0
    pred = det.run_frame(df, valid.to_numpy())

    results = {"label": "[M] mesuré, dataset v0 synthétique, baseline à seuils PROVISOIRES",
               "avertissement": "Seuils réglés sur train+val (MAR-1) : le score val est optimiste.",
               "thresholds": det.thr}
    for sp in ["train", "val"]:
        m = (df["split"] == sp) & valid
        results[sp] = evaluate_states(df.loc[m, "state_label"], pred[m.to_numpy()])

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for sp in ["train", "val"]:
        r = results[sp]
        print(f"[{sp}] n={r['n']}  F1 macro={r['f1_macro']}  accuracy={r['accuracy']}")
        for name, c in r["per_class"].items():
            print(f"    {name:<13} P={c['precision']:.3f}  R={c['recall']:.3f}  F1={c['f1']:.3f}  (n={c['support']})")
        print("    matrice (lignes=vrai, colonnes=prédit) :", r["confusion_matrix_rows_true_cols_pred"])
        print(f"    fausses alarmes={r['false_alarm_rate']}  Danger manqué={r['danger_missed_rate']}"
              f"  Danger vu comme Normal={r['danger_as_normal_rate']}")
    print("Écrit :", OUT)


if __name__ == "__main__":
    main()