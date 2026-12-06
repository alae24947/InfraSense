"""J2 : entraîne le modèle de dérive LIVRÉ (fog-0.2.0) sur dataset v1 et écrit sa fiche.

Lancement (depuis 02_Code_Source, venv actif), APRÈS train_compensation_v1.py et study_j2_selection.py :
    python ia/training/train_fog_drift_v1.py
Choix (justifiés dans ia/evaluation/results/j2_selection.json, CV par séquence sur train seul) :
  - régression logistique multinomiale, C=10, class_weight="balanced", argmax (pas de seuil Danger :
    le réglage de tau et de C n'améliorait ni le F1 ni le Danger manqué) ;
  - 4 indicateurs multi-échelle : médianes causales 4 / 12 / 24 du ratio compensé + tendance (med4 - med24).
    Pas d'indicateur crack_mm : non informatif en v1 et exposé aux pannes non détectées du capteur de fissure.
Apprentissage sur les fenêtres VALIDES du split TRAIN, avec la compensation livrée (compensation_v1.json).
Val sert uniquement à la fiche (métriques), test jamais lu.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.anomaly_detection.advanced import DEFAULT_MODEL_PATH, MODEL_VERSION, DriftModel  # noqa: E402
from fog.anomaly_detection.features import MultiScaleTracker  # noqa: E402
from fog.anomaly_detection.inference import check_validity  # noqa: E402
from fog.temperature_compensation.compensation import DEFAULT_MODEL_PATH as COMP_PATH  # noqa: E402
from fog.temperature_compensation.compensation import TemperatureCompensator  # noqa: E402
from ia.datasets.loader import load_dataset, sha256_short  # noqa: E402
from ia.evaluation.fog_metrics import evaluate_states  # noqa: E402
from ia.evaluation.study_j2_selection import MULTI, logreg  # noqa: E402

DEFAULT_DATA = ROOT / "04_Donnees" / "dataset_v1.csv"
SELECTION = ROOT / "02_Code_Source" / "ia" / "evaluation" / "results" / "j2_selection.json"
C, CLASS_WEIGHT = 10.0, "balanced"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA)
    ap.add_argument("--out", type=Path, default=DEFAULT_MODEL_PATH)
    a = ap.parse_args()
    df = load_dataset(a.data)
    df = df[df["split"].isin(["train", "val"])].reset_index(drop=True)      # le test n'est PAS lu
    valid = np.array([check_validity(r.t_c, r.f_hz, r.crack_mm, r.rms_g, r.peak_g, r.crest) is None
                      for r in df.itertuples()])
    comp = TemperatureCompensator.load(COMP_PATH)
    X = MultiScaleTracker(comp).run_frame(df, valid)[MULTI].to_numpy()
    y = df["state_label"].to_numpy()
    tr = (df["split"] == "train").to_numpy() & valid
    va = (df["split"] == "val").to_numpy() & valid
    pipe = logreg(C).fit(X[tr], y[tr])
    val = evaluate_states(y[va], pipe.predict(X[va]))
    sel = json.loads(SELECTION.read_text(encoding="utf-8")) if SELECTION.exists() else {}
    card = {
        "name": "fog_drift_logreg_multiscale", "version": MODEL_VERSION, "type": "multinomial_logistic_regression",
        "features": MULTI, "target": "state_label (0 Normal, 1 Surveillance, 2 Danger)",
        "training_data": f"{a.data.name} sha256:{sha256_short(a.data)} (split train, fenêtres valides, n={int(tr.sum())})",
        "compensation": f"{COMP_PATH.name} ({comp.card.get('version', '?')})",
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "hyperparameters": {"C": C, "class_weight": CLASS_WEIGHT, "scales": [4, 12, 24], "decision": "argmax"},
        "metrics_val": {"label": "[M] split val (36 séquences, 4 avec dommage) ; jamais utilisé pour choisir", **val},
        "metrics_cv_train": {"label": "[M] CV par séquence (5 plis) sur train seul",
                             **sel.get("selection_cv_train", {}).get("summary", {}).get("L1_logreg_multi", {})},
        "notes": ["f_healthy_hz, d_true, regime jamais en entrée.",
                  "Val : seulement 4 séquences avec dommage -> IC 95 % larges (voir j2_selection.json).",
                  "Remplace fog-0.1.0 (v0, 5 indicateurs) dans infer() ; fog-0.1.0 reste la source de l'export int8 Edge.",
                  "Test non utilisé."],
    }
    m = DriftModel.from_sklearn(pipe, card, features=MULTI)
    print(f"{a.data.name} sha256:{sha256_short(a.data)} | train={int(tr.sum())} fenêtres | val={int(va.sum())} fenêtres")
    print(f"val : F1 macro={val['f1_macro']:.3f}  fausses alarmes={val['false_alarm_rate']:.3f}  "
          f"Danger manqué={val['danger_missed_rate']:.3f}  Danger->Normal={val['danger_as_normal_rate']:.3f}")
    print("matrice (lignes=vrai) :", val["confusion_matrix_rows_true_cols_pred"])
    print("Écrit :", m.save(a.out))


if __name__ == "__main__":
    main()
