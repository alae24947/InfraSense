"""MAR-7 : calcul CAUSAL des indicateurs de dérive pour le Fog (aucun futur utilisé).

Pour chaque fenêtre valide, on garde l'historique des `window` dernières fenêtres valides
(par clé, ex. séquence ou bâtiment) et on calcule 5 indicateurs :

    ratio_med  : médiane du ratio f_hz / f_attendue(T) sur l'historique
    ratio_cur  : ratio de la fenêtre courante
    crack_mm   : ouverture de fissure courante
    crack_med  : médiane de crack_mm sur l'historique
    crack_rise : crack_mm courant moins le plus ancien crack_mm de l'historique (tendance)

f_healthy_hz, regime et state_label ne sont JAMAIS utilisés ici.
"""
from __future__ import annotations

import math
from collections import deque
from statistics import median
from typing import Deque, Dict, Hashable, Tuple

import numpy as np

FEATURES = ["ratio_med", "ratio_cur", "crack_mm", "crack_med", "crack_rise"]


class FeatureTracker:
    def __init__(self, compensator=None, window: int = 6):
        if window < 1:
            raise ValueError("window doit être >= 1")
        if compensator is None:
            from fog.temperature_compensation import load_default
            compensator = load_default()
        self.comp = compensator
        self.window = int(window)
        self._hist: Dict[Hashable, Tuple[Deque[float], Deque[float]]] = {}

    def reset(self, key: Hashable = None) -> None:
        if key is None:
            self._hist.clear()
        else:
            self._hist.pop(key, None)

    def update(self, key: Hashable, bldg: str, t_c: float, f_hz: float, crack_mm: float) -> np.ndarray:
        """Ajoute une fenêtre VALIDE et renvoie le vecteur de 5 indicateurs (float64)."""
        for name, v in (("t_c", t_c), ("f_hz", f_hz), ("crack_mm", crack_mm)):
            if not math.isfinite(float(v)):
                raise ValueError(f"{name} doit être fini (reçu {v!r}) ; ne pas appeler update sur une fenêtre non valide.")
        ratio = self.comp.ratio(float(t_c), float(f_hz), bldg)
        r, c = self._hist.setdefault(key, (deque(maxlen=self.window), deque(maxlen=self.window)))
        r.append(ratio)
        c.append(float(crack_mm))
        return np.array([median(r), ratio, float(crack_mm), median(c), float(crack_mm) - c[0]], dtype=float)

    def run_frame(self, df, valid) -> np.ndarray:
        """Matrice (n, 5) alignée sur df ; NaN sur les lignes non valides."""
        valid = np.asarray(valid, dtype=bool)
        if len(valid) != len(df):
            raise ValueError("valid et df doivent avoir la même longueur.")
        self.reset()
        X = np.full((len(df), len(FEATURES)), np.nan)
        pos = {idx: i for i, idx in enumerate(df.index)}
        for _, g in df.groupby("seq_id", sort=False):
            for idx, row in g.sort_values("ts_ms").iterrows():
                i = pos[idx]
                if valid[i]:
                    X[i] = self.update(row["seq_id"], str(row["bldg"]), row["t_c"], row["f_hz"], row["crack_mm"])
        return X

# =====================================================================================================
# v2 (dataset v1, J2) : indicateurs MULTI-ÉCHELLE, toujours causaux.
#
# Pourquoi : l'étude v1 (01_Rapport/V1_etude_finalistes_fog.txt) montre qu'une seule médiane (k=6 ou 12)
# impose un compromis retard / bruit, alors que trois médianes (4, 12, 24) + leur différence (tendance)
# réduisent nettement le Danger manqué. Le tracker calcule un SUR-ENSEMBLE d'indicateurs ; chaque modèle
# choisit ses colonnes par NOM (liste enregistrée dans son JSON) : pas de décalage d'ordre possible.
#
# Les indicateurs « crack_* » sont calculés pour l'étude seulement : le modèle livré (fog-0.2.0) ne les
# utilise pas (voir README_J2 : non informatifs en v1 et sensibles aux pannes non détectées du capteur
# de fissure, « drift » et « crack_stuck »).
# =====================================================================================================
ALL_FEATURES_V2 = ["ratio_cur", "ratio_med4", "ratio_med12", "ratio_med24", "ratio_trend",
                   "crack_mm", "crack_med12", "crack_rise12"]
SCALES_V2 = (4, 12, 24)


class MultiScaleTracker:
    """Historique causal par clé (nœud) des ratios f_hz / f_attendue(T) et de crack_mm.

    `update()` ne doit être appelé QUE sur des fenêtres valides : une fenêtre invalide n'entre jamais
    dans l'historique (même règle que la baseline et que l'évaluation hors ligne).
    """

    def __init__(self, compensator=None, scales=SCALES_V2):
        scales = tuple(int(s) for s in scales)
        if len(scales) != 3 or not (1 <= scales[0] < scales[1] < scales[2]):
            raise ValueError("scales doit contenir 3 tailles croissantes >= 1, ex. (4, 12, 24).")
        if compensator is None:
            from fog.temperature_compensation import load_default
            compensator = load_default()
        self.comp = compensator
        self.scales = scales
        self._hist: Dict[Hashable, Tuple[Deque[float], Deque[float]]] = {}

    def reset(self, key: Hashable = None) -> None:
        if key is None:
            self._hist.clear()
        else:
            self._hist.pop(key, None)

    def history_length(self, key: Hashable) -> int:
        h = self._hist.get(key)
        return 0 if h is None else len(h[0])

    def update(self, key: Hashable, bldg: str, t_c: float, f_hz: float, crack_mm: float = float("nan")) -> Dict[str, float]:
        """Ajoute une fenêtre VALIDE ; renvoie le dictionnaire des indicateurs ALL_FEATURES_V2.

        Lève KeyError (bâtiment inconnu) ou ValueError (entrée non finie) SANS modifier l'historique.
        crack_mm peut être NaN (capteur absent) : seuls les indicateurs crack_* valent alors NaN.
        """
        for name, v in (("t_c", t_c), ("f_hz", f_hz)):
            if not math.isfinite(float(v)):
                raise ValueError(f"{name} doit être fini (reçu {v!r}) ; ne pas appeler update sur une fenêtre non valide.")
        ratio = self.comp.ratio(float(t_c), float(f_hz), bldg)       # peut lever : rien n'est encore modifié
        s1, s2, s3 = self.scales
        r, c = self._hist.setdefault(key, (deque(maxlen=s3), deque(maxlen=s3)))
        r.append(ratio)
        c.append(float(crack_mm))
        rl = list(r)
        m1, m2, m3 = median(rl[-s1:]), median(rl[-s2:]), median(rl)
        cl = [v for v in list(c)[-s2:] if math.isfinite(v)]
        crack_ok = math.isfinite(float(crack_mm)) and len(cl) > 0
        return {
            "ratio_cur": ratio, "ratio_med4": m1, "ratio_med12": m2, "ratio_med24": m3, "ratio_trend": m1 - m3,
            "crack_mm": float(crack_mm),
            "crack_med12": median(cl) if crack_ok else float("nan"),
            "crack_rise12": float(crack_mm) - cl[0] if crack_ok else float("nan"),
        }

    def run_frame(self, df, valid):
        """DataFrame (index de df, colonnes ALL_FEATURES_V2) ; NaN sur les lignes non valides.

        Rejoue chaque séquence dans l'ordre temporel avec la clé seq_id : exactement ce que fait le
        service Fog message par message (même code => pas d'écart entraînement / production).
        """
        import pandas as pd
        valid = np.asarray(valid, dtype=bool)
        if len(valid) != len(df):
            raise ValueError("valid et df doivent avoir la même longueur.")
        self.reset()
        X = np.full((len(df), len(ALL_FEATURES_V2)), np.nan)
        pos = {idx: i for i, idx in enumerate(df.index)}
        crack = "crack_mm" in df.columns
        for _, g in df.groupby("seq_id", sort=False):
            for row in g.sort_values("ts_ms", kind="stable").itertuples():
                i = pos[row.Index]
                if valid[i]:
                    d = self.update(row.seq_id, str(row.bldg), row.t_c, row.f_hz, row.crack_mm if crack else float("nan"))
                    X[i] = [d[k] for k in ALL_FEATURES_V2]
        return pd.DataFrame(X, index=df.index, columns=ALL_FEATURES_V2)
