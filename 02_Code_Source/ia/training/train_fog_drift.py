"""MAR-7 : entraîne le modèle avancé de dérive (Fog) et le compare à la baseline.

Lancement (depuis 02_Code_Source) :
    .venv/bin/python ia/training/train_fog_drift.py

Protocole (le split TEST n'est jamais lu ici) :
  1. Sélection : validation croisée « leave-one-sequence-out » sur train+val (4 candidats + baseline),
     car val ne contient qu'une séquence de fissuration. Les prédictions hors-pli sont regroupées.
  2. Modèle livré : régression logistique APPRISE SUR TRAIN SEULEMENT, évaluée sur val.
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import LeaveOneGroupOut
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.anomaly_detection.advanced import V0_MODEL_PATH as DEFAULT_MODEL_PATH, DriftModel  # noqa: E402  (v0 ; le modèle v1 vient de train_fog_drift_v1.py)
from fog.anomaly_detection.baseline import V0_THRESHOLDS_PATH, load_thresholds  # noqa: E402
MODEL_VERSION = "fog-0.1.0"
from fog.anomaly_detection.baseline import BaselineDetector  # noqa: E402
from fog.anomaly_detection.features import FEATURES, FeatureTracker  # noqa: E402
from fog.temperature_compensation import V0_MODEL_PATH as COMP_V0_PATH, TemperatureCompensator  # noqa: E402
from ia.evaluation.fog_metrics import evaluate_states  # noqa: E402

DATA = ROOT / "04_Donnees" / "dataset_v0.csv"
RES = ROOT / "02_Code_Source" / "ia" / "evaluation" / "results"
INVALID = ["shock", "sensor_fault"]

CANDIDATES = {
    "logistic_regression": lambda: make_pipeline(
        StandardScaler(), LogisticRegression(C=10, class_weight="balanced", max_iter=2000)),
    "decision_tree_d3": lambda: DecisionTreeClassifier(
        max_depth=3, min_samples_leaf=5, class_weight="balanced", random_state=0),
    "random_forest": lambda: RandomForestClassifier(
        n_estimators=100, max_depth=4, min_samples_leaf=3, class_weight="balanced", random_state=0),
    "gradient_boosting": lambda: GradientBoostingClassifier(n_estimators=100, max_depth=2, random_state=0),
}


def line(name: str, r: dict) -> None:
    print(f"  {name:<22} F1 macro={r['f1_macro']:.3f}  fausses alarmes={r['false_alarm_rate']:.3f}  "
          f"Danger manqué={r['danger_missed_rate']:.3f}  Danger->Normal={r['danger_as_normal_rate']:.3f}")


def main() -> None:
    df = pd.read_csv(DATA)
    df = df[df["split"].isin(["train", "val"])].reset_index(drop=True)  # TEST EXCLU
    valid = (~df["regime"].isin(INVALID)).to_numpy()
    comp = TemperatureCompensator.load(COMP_V0_PATH)
    X_all = FeatureTracker(comp).run_frame(df, valid)
    base_all = BaselineDetector(comp, load_thresholds(V0_THRESHOLDS_PATH)).run_frame(df, valid)

    # ---- 1. sélection : leave-one-sequence-out sur train+val ----------------------------
    Xv, yv, gv, bv = X_all[valid], df["state_label"].to_numpy()[valid], df["seq_id"].to_numpy()[valid], base_all[valid]
    cv = {"baseline (seuils)": evaluate_states(yv, bv)}
    for name, make in CANDIDATES.items():
        oof = np.zeros(len(yv), dtype=int)
        for a, b in LeaveOneGroupOut().split(Xv, yv, gv):
            oof[b] = make().fit(Xv[a], yv[a]).predict(Xv[b])
        cv[name] = evaluate_states(yv, oof)
    print(f"[1] Validation croisée par séquence, train+val ({len(yv)} fenêtres valides, {len(set(gv))} séquences)")
    for name, r in cv.items():
        line(name, r)

    # ---- 2. modèle livré : fit sur TRAIN, évalué sur VAL ---------------------------------
    tr = ((df["split"] == "train").to_numpy()) & valid
    va = ((df["split"] == "val").to_numpy()) & valid
    pipe = CANDIDATES["logistic_regression"]().fit(X_all[tr], df["state_label"].to_numpy()[tr])
    val_adv = evaluate_states(df["state_label"].to_numpy()[va], pipe.predict(X_all[va]))
    val_base = evaluate_states(df["state_label"].to_numpy()[va], base_all[va])
    print("[2] Modèle livré (régression logistique, fit sur train), évalué sur val")
    line("baseline (seuils)", val_base)
    line("logistic_regression", val_adv)
    print("    matrice baseline :", val_base["confusion_matrix_rows_true_cols_pred"])
    print("    matrice avancé   :", val_adv["confusion_matrix_rows_true_cols_pred"])

    card = {
        "name": "fog_drift_logreg", "version": MODEL_VERSION, "type": "multinomial_logistic_regression",
        "features": FEATURES, "target": "state_label (0 Normal, 1 Surveillance, 2 Danger)",
        "training_data": f"{DATA.name} sha256:{hashlib.sha256(DATA.read_bytes()).hexdigest()[:16]} (split train, fenêtres valides)",
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "hyperparameters": {"C": 10, "class_weight": "balanced", "window": 6},
        "metrics_val": {"label": "[M] dataset v0 synthétique ; val = 1 seule séquence de fissuration (fragile)",
                        "advanced": val_adv, "baseline": val_base},
        "metrics_cv_leave_one_sequence_out_train_val": cv,
        "notes": ["f_healthy_hz jamais utilisée en entrée.",
                  "Choix du modèle : écarts entre candidats dans le bruit (5 séquences de fissuration) ; "
                  "régression logistique retenue pour sa lisibilité et son export JSON sans scikit-learn.",
                  "Seuils de la baseline réglés sur train+val : sa comparaison en CV lui est favorable.",
                  "Test non utilisé."],
    }
    DriftModel.from_sklearn(pipe, card, features=FEATURES).save(DEFAULT_MODEL_PATH)
    RES.mkdir(parents=True, exist_ok=True)
    (RES / "fog_cv_selection.json").write_text(json.dumps(cv, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (RES / "advanced_val.json").write_text(json.dumps({"advanced": val_adv, "baseline": val_base}, indent=2,
                                                      ensure_ascii=False) + "\n", encoding="utf-8")
    print("Écrit :", DEFAULT_MODEL_PATH)
    print("Écrit :", RES / "fog_cv_selection.json")
    print("Écrit :", RES / "advanced_val.json")


if __name__ == "__main__":
    main()