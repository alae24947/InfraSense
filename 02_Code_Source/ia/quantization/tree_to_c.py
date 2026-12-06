"""Export d'un arbre de décision scikit-learn vers un fichier C (model.h) pour l'ESP32.

Pourquoi un exporteur maison plutôt que micromlgen/emlearn ?
  - aucune dépendance supplémentaire (donc rien à installer ni à casser sur M1) ;
  - le code généré est court, lisible et vérifiable ;
  - parité EXACTE avec scikit-learn : chaque seuil est arrondi en float32 de façon
    à ce que `x <= seuil` donne le même résultat que scikit-learn pour toute entrée float32.

Ce modèle utilise des seuils en float32. Ce N'EST PAS une quantification int8.
"""
from __future__ import annotations

import numpy as np
from sklearn.tree import DecisionTreeClassifier


def float32_floor(t: float) -> np.float32:
    """Plus grand float32 <= t (pour que `x <= t` soit identique en float32)."""
    f = np.float32(t)
    if float(f) > t:
        f = np.nextafter(f, np.float32(-np.inf))
    return f


def _lit(v: np.float32) -> str:
    return f"{float(v):.9g}f"


def _leaf_info(t, node: int):
    v = t.value[node][0].astype(float)
    p1 = round(float(v[1] / v.sum()), 6) if v.sum() > 0 else 0.0
    return int(np.argmax(v)), p1


def _const_leaf(t, node: int):
    """(classe, score) si tout le sous-arbre donne exactement la même sortie, sinon None.
    Sert à supprimer les découpages inutiles (bruit numérique de scikit-learn sur les noeuds purs)."""
    if t.children_left[node] == -1:
        return _leaf_info(t, node)
    a = _const_leaf(t, int(t.children_left[node]))
    b = _const_leaf(t, int(t.children_right[node]))
    return a if (a is not None and a == b) else None


def structure(clf: DecisionTreeClassifier) -> dict:
    """Nombre de noeuds, feuilles et profondeur de l'arbre RÉELLEMENT exporté (après simplification)."""
    t = clf.tree_

    def rec(node: int) -> tuple[int, int, int]:
        if t.children_left[node] == -1 or _const_leaf(t, node) is not None:
            return 1, 1, 0
        n1, l1, d1 = rec(int(t.children_left[node]))
        n2, l2, d2 = rec(int(t.children_right[node]))
        return 1 + n1 + n2, l1 + l2, 1 + max(d1, d2)

    n, l, d = rec(0)
    return {"n_nodes": n, "n_leaves": l, "depth": d}


def tree_to_c(clf: DecisionTreeClassifier, feature_names: list[str], prefix: str = "edge_shock",
              header_comment: str = "") -> str:
    """Retourne le texte du fichier .h. Classes attendues : [0, 1]."""
    if list(clf.classes_) != [0, 1]:
        raise ValueError(f"classes_ attendues [0, 1], obtenues {list(clf.classes_)}")
    if clf.n_features_in_ != len(feature_names):
        raise ValueError("feature_names ne correspond pas au nombre de features du modèle.")
    t = clf.tree_
    guard = f"{prefix.upper()}_MODEL_H"

    def leaf(node: int, ind: str) -> str:
        cls, p1 = _leaf_info(t, node)
        return (f"{ind}if (score) *score = {p1:.6f}f;\n"
                f"{ind}return {cls};\n")

    def walk(node: int, depth: int) -> str:
        ind = "    " * (depth + 1)
        if t.children_left[node] == -1 or _const_leaf(t, node) is not None:
            return leaf(node, ind)
        fi = int(t.feature[node])
        thr = _lit(float32_floor(float(t.threshold[node])))
        return (f"{ind}if (x[{fi}] <= {thr}) {{  /* {feature_names[fi]} */\n"
                f"{walk(int(t.children_left[node]), depth + 1)}"
                f"{ind}}} else {{\n"
                f"{walk(int(t.children_right[node]), depth + 1)}"
                f"{ind}}}\n")

    order = "\n".join(f" *   x[{i}] = {n}" for i, n in enumerate(feature_names))
    return (
        f"/* FICHIER GÉNÉRÉ AUTOMATIQUEMENT : ne pas modifier à la main.\n"
        f" * {header_comment}\n"
        f" * Ordre des features (identique au firmware) :\n{order}\n"
        f" * Retour : 1 = choc, 0 = pas de choc. `score` (peut être NULL) = proportion de la\n"
        f" * classe choc dans la feuille (pondérée par class_weight) : NON calibrée.\n"
        f" * Seuils en float32 (PAS de quantification int8). Aucune variable globale.\n"
        f" */\n"
        f"#ifndef {guard}\n#define {guard}\n\n"
        f"#define {prefix.upper()}_N_FEATURES {len(feature_names)}\n\n"
        f"static inline int {prefix}_predict(const float *x, float *score) {{\n"
        f"{walk(0, 0)}"
        f"}}\n\n#endif /* {guard} */\n"
    )