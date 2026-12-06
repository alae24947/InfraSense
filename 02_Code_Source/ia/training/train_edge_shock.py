"""MAR-3 : modèle de détection de choc pour l'Edge (arbre de décision) + export C.

Lancement (depuis 02_Code_Source, venv actif) :
    .venv/bin/python ia/training/train_edge_shock.py

Entrées du modèle : rms_g, peak_g, crest (seules features calculables par le firmware, contrat 4.4).
Interdit : f_healthy_hz, state_label, regime (fuite). Le split test n'est pas utilisé ici.
Sorties (dans ia/quantization/edge_shock/) : model.h et model_card.json.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.tree import DecisionTreeClassifier

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "02_Code_Source"))  # pour importer ia.quantization

from ia.quantization.tree_to_c import structure, tree_to_c  # noqa: E402

DATA = ROOT / "04_Donnees" / "dataset_v0.csv"
OUT_DIR = ROOT / "02_Code_Source" / "ia" / "quantization" / "edge_shock"
FEATURES = ["rms_g", "peak_g", "crest"]
VERSION = "edge-0.1.0"
TREE_PARAMS = dict(max_depth=3, min_samples_leaf=5, class_weight="balanced", random_state=0)


def baseline_rule(df: pd.DataFrame) -> np.ndarray:
    """Règle à seuils de MAR-1 (modèle de référence) : peak >= 0.05 ou (crest >= 6.5 et rms >= 0.008)."""
    return ((df["peak_g"] >= 0.05) | ((df["crest"] >= 6.5) & (df["rms_g"] >= 0.008))).astype(int).to_numpy()


def scores(y, p) -> dict:
    tn, fp, fn, tp = confusion_matrix(y, p, labels=[0, 1]).ravel()
    return {"precision": round(float(precision_score(y, p, zero_division=0)), 4),
            "recall": round(float(recall_score(y, p, zero_division=0)), 4),
            "f1": round(float(f1_score(y, p, zero_division=0)), 4),
            "tp": int(tp), "fp": int(fp), "fn": int(fn), "tn": int(tn)}


def main() -> None:
    df = pd.read_csv(DATA)
    tr, va = df[df["split"] == "train"], df[df["split"] == "val"]
    Xtr, ytr = tr[FEATURES].to_numpy(dtype=np.float32), tr["shock_label"].to_numpy()
    Xva, yva = va[FEATURES].to_numpy(dtype=np.float32), va["shock_label"].to_numpy()

    clf = DecisionTreeClassifier(**TREE_PARAMS).fit(Xtr, ytr)

    res = {
        "baseline_rule_val": scores(yva, baseline_rule(va)),
        "tree_float32_val": scores(yva, clf.predict(Xva)),
    }

    # Stabilité : validation croisée PAR SÉQUENCE sur le train (val trop petit : 6 chocs).
    cv = StratifiedGroupKFold(n_splits=4, shuffle=True, random_state=0)
    f1s = []
    for a, b in cv.split(Xtr, ytr, groups=tr["seq_id"]):
        m = DecisionTreeClassifier(**TREE_PARAMS).fit(Xtr[a], ytr[a])
        f1s.append(f1_score(ytr[b], m.predict(Xtr[b]), zero_division=0))
    res["tree_cv_f1_by_sequence_train"] = {"folds": [round(float(x), 4) for x in f1s],
                                          "mean": round(float(np.mean(f1s)), 4),
                                          "std": round(float(np.std(f1s)), 4)}

    # Faux positifs sur les pannes capteur (val) : doivent rester à 0.
    sf = va["regime"] == "sensor_fault"
    res["false_shocks_on_sensor_fault_val"] = int(clf.predict(Xva[sf.to_numpy()]).sum())

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    st = structure(clf)  # arbre réellement exporté (découpages inutiles supprimés)
    header = (f"{VERSION} | arbre depth={st['depth']} feuilles={st['n_leaves']} | "
              f"features={FEATURES} | donnees=dataset_v0.csv (train)")
    c_text = tree_to_c(clf, FEATURES, prefix="edge_shock", header_comment=header)
    (OUT_DIR / "model.h").write_text(c_text, encoding="utf-8")

    card = {
        "name": "edge_shock_tree", "version": VERSION, "type": "DecisionTreeClassifier",
        "features": FEATURES, "target": "shock_label", "params": TREE_PARAMS,
        "n_nodes": st["n_nodes"], "n_leaves": st["n_leaves"],
        "depth": st["depth"], "model_h_bytes": len(c_text.encode("utf-8")),
        "ram_static_bytes_E": 0,
        "notes": ["[E] RAM statique 0 octet : aucune variable globale ; pile de quelques octets.",
                  "Flash réelle : à mesurer à la compilation ESP32 (Yasmine), pas estimée ici.",
                  "Seuils float32 : PAS de quantification int8.",
                  "Données synthétiques v0 : chocs trivialement séparables (F1 = 1,0 partout) : "
                  "ces scores ne prouvent pas la robustesse ; val = 6 chocs seulement."],
        "metrics": res,
    }
    (OUT_DIR / "model_card.json").write_text(json.dumps(card, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"Arbre exporté : profondeur={st['depth']}, feuilles={st['n_leaves']}, noeuds={st['n_nodes']}")
    for k, v in res.items():
        print(f"{k}: {v}")
    print("Écrit :", OUT_DIR / "model.h")
    print("Écrit :", OUT_DIR / "model_card.json")


if __name__ == "__main__":
    main()