"""MAR-4/5 : quantifie le modèle de dérive en int8, MESURE la perte et exporte le C.

Lancement (depuis 02_Code_Source, venv actif) :
    .venv/bin/python ia/quantization/run_quantization.py

Protocole (le split TEST n'est jamais lu) :
  - modèle de référence : régression logistique float64 déjà livrée (fit sur train) ;
  - calibration de l'échelle des entrées : fenêtres valides du TRAIN ;
  - évaluation : val (F1, fausses alarmes, Danger manqué) + accord avec la référence sur train+val.
Sorties :
  ia/evaluation/results/quantization_val.json
  ia/quantization/fog_drift/model_q8.h  et  model_card.json
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.anomaly_detection.advanced import V0_MODEL_PATH as DEFAULT_MODEL_PATH, DriftModel  # noqa: E402  (export int8 = modèle v0 à 5 indicateurs)
from fog.anomaly_detection.features import FEATURES, FeatureTracker  # noqa: E402
from fog.temperature_compensation import V0_MODEL_PATH as COMP_V0_PATH, TemperatureCompensator  # noqa: E402
from ia.evaluation.fog_metrics import evaluate_states  # noqa: E402
from ia.quantization.int8_logreg import (Int8DriftModel, float32_bytes, float64_bytes,  # noqa: E402
                                         predict_float32, predict_w8_float_activations)

DATA = ROOT / "04_Donnees" / "dataset_v0.csv"
OUT_DIR = ROOT / "02_Code_Source" / "ia" / "quantization" / "fog_drift"
RES = ROOT / "02_Code_Source" / "ia" / "evaluation" / "results" / "quantization_val.json"
INVALID = ["shock", "sensor_fault"]


def main() -> None:
    df = pd.read_csv(DATA)
    df = df[df["split"].isin(["train", "val"])].reset_index(drop=True)  # TEST EXCLU
    valid = (~df["regime"].isin(INVALID)).to_numpy()
    X = FeatureTracker(TemperatureCompensator.load(COMP_V0_PATH)).run_frame(df, valid)
    y = df["state_label"].to_numpy()
    tr = (df["split"] == "train").to_numpy() & valid
    va = (df["split"] == "val").to_numpy() & valid
    both = valid

    ref = DriftModel.load(DEFAULT_MODEL_PATH)
    q = Int8DriftModel.from_float(ref, X[tr])

    variants = {
        "float64 (référence)": (lambda A: ref.predict(A), float64_bytes(ref)),
        "float32": (lambda A: predict_float32(ref, A), float32_bytes(ref)),
        "int8 poids (W8)": (lambda A: predict_w8_float_activations(q, A), q.param_bytes()),
        "int8 poids + entrées (W8A8)": (lambda A: q.predict(A), q.param_bytes()),
    }
    ref_all = ref.predict(X[both])
    results = {}
    print(f"Fenêtres valides : train={int(tr.sum())}  val={int(va.sum())}   "
          f"valeurs d'entrée saturées (±127) sur train+val : {q.n_clipped(X[both])}")
    print(f"{'variante':<30}{'octets':>8}{'F1 macro':>10}{'fausses al.':>13}{'Danger manq.':>14}{'accord réf.':>13}")
    for name, (fn, nbytes) in variants.items():
        m = evaluate_states(y[va], fn(X[va]))
        agree = float(np.mean(fn(X[both]) == ref_all))
        results[name] = {"param_bytes": nbytes, "f1_macro_val": m["f1_macro"],
                         "false_alarm_rate_val": m["false_alarm_rate"],
                         "danger_missed_rate_val": m["danger_missed_rate"],
                         "agreement_with_float64_train_val": round(agree, 4),
                         "confusion_val": m["confusion_matrix_rows_true_cols_pred"]}
        print(f"{name:<30}{nbytes:>8}{m['f1_macro']:>10.4f}{m['false_alarm_rate']:>13.4f}"
              f"{m['danger_missed_rate']:>14.4f}{agree:>13.4f}")

    ref_f1 = results["float64 (référence)"]["f1_macro_val"]
    loss = round(ref_f1 - results["int8 poids + entrées (W8A8)"]["f1_macro_val"], 4)
    print(f"\nPerte de F1 macro (val) float64 -> W8A8 : {loss}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    header = (f"drift-q8-0.1.0 | features={FEATURES} | source={DEFAULT_MODEL_PATH.name} | "
              f"calibration=train valide | {q.param_bytes()} octets de paramètres")
    (OUT_DIR / "model_q8.h").write_text(q.to_c("edge_drift", header), encoding="utf-8")
    card = {
        "name": "edge_drift_logreg_int8", "version": "drift-q8-0.1.0",
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "type": "multinomial_logistic_regression, poids int8 par classe, entrées int8, accumulateur int32",
        "features": FEATURES, "x_scale": float(q.x_scale), "w_scale": q.w_scale.tolist(),
        "label": "[M] dataset v0 synthétique ; val = 1 seule séquence de fissuration (fragile). "
                 "Tailles : octets de paramètres sérialisés [M]. RAM/Flash/temps ESP32 : à mesurer à la compilation.",
        "results": results, "f1_loss_float64_to_w8a8_val": loss,
        "notes": ["Quantification int8 RÉELLEMENT appliquée (poids ET entrées).",
                  "Le modèle n'a que 28 paramètres : le gain de taille est minuscule ; l'intérêt est la méthode.",
                  "Les indicateurs (ratio, médiane, historique de 6 fenêtres) sont calculés par le firmware en float.",
                  "f_healthy_hz jamais utilisée ; test non utilisé."],
    }
    RES.parent.mkdir(parents=True, exist_ok=True)
    RES.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (OUT_DIR / "model_card.json").write_text(json.dumps(card, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("Écrit :", OUT_DIR / "model_q8.h")
    print("Écrit :", OUT_DIR / "model_card.json")
    print("Écrit :", RES)


if __name__ == "__main__":
    main()
