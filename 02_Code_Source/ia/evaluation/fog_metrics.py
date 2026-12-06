"""Métriques d'évaluation de l'état structurel (0 Normal, 1 Surveillance, 2 Danger)."""
from __future__ import annotations

import numpy as np
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support

LABELS = [0, 1, 2]
NAMES = {0: "Normal", 1: "Surveillance", 2: "Danger"}


def evaluate_states(y_true, y_pred) -> dict:
    y_true, y_pred = np.asarray(y_true, dtype=int), np.asarray(y_pred, dtype=int)
    if y_true.shape != y_pred.shape or y_true.ndim != 1:
        raise ValueError("y_true et y_pred doivent être des vecteurs de même longueur.")
    if len(y_true) == 0:
        raise ValueError("Aucune donnée à évaluer.")
    if not (np.isin(y_true, LABELS).all() and np.isin(y_pred, LABELS).all()):
        raise ValueError("Les états doivent valoir 0, 1 ou 2.")
    p, r, f, s = precision_recall_fscore_support(y_true, y_pred, labels=LABELS, zero_division=0)
    cm = confusion_matrix(y_true, y_pred, labels=LABELS)
    normal, danger = y_true == 0, y_true == 2
    return {
        "n": int(len(y_true)),
        "per_class": {NAMES[k]: {"precision": round(float(p[i]), 4), "recall": round(float(r[i]), 4),
                                 "f1": round(float(f[i]), 4), "support": int(s[i])}
                      for i, k in enumerate(LABELS)},
        "f1_macro": round(float(np.mean(f)), 4),
        "accuracy": round(float(np.mean(y_true == y_pred)), 4),
        "confusion_matrix_rows_true_cols_pred": cm.tolist(),
        # H1 : part des fenêtres Normales qui déclenchent Surveillance ou Danger.
        "false_alarm_rate": round(float(np.mean(y_pred[normal] >= 1)), 4) if normal.any() else None,
        # Danger manqué : part des fenêtres Danger classées Normal ou Surveillance.
        "danger_missed_rate": round(float(np.mean(y_pred[danger] < 2)), 4) if danger.any() else None,
        # Danger totalement ignoré : classé Normal (le pire cas).
        "danger_as_normal_rate": round(float(np.mean(y_pred[danger] == 0)), 4) if danger.any() else None,
    }