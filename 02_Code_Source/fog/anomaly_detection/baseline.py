"""MAR-6 : baseline de détection de dérive (règle à seuils, couche Fog).

Pour chaque fenêtre valide :
    ratio = f_hz / f_attendue(T)          (compensation par bâtiment, MAR-2)
    ratio_med = médiane des `window` derniers ratios valides (causale : pas de futur)
    état 2 (Danger)       si ratio_med <= danger.ratio_max       ou crack_mm >= danger.crack_mm_min
    état 1 (Surveillance) si ratio_med <= surveillance.ratio_max ou crack_mm >= surveillance.crack_mm_min
    état 0 (Normal)       sinon

Fenêtre non valide (choc ou panne capteur) : f_hz n'est pas fiable. On NE recalcule PAS l'état
et on ne l'ajoute pas à l'historique : on renvoie le dernier état valide (0 au départ).

Les règles sur crack_mm sont OPTIONNELLES (valeur null = désactivée) : en v1 l'état ne dépend que de d.
f_healthy_hz n'est jamais utilisé.

Fichiers de seuils (J2, 4 déc.) :
  - thresholds_fog-0.2.0.json : dataset v1, médiane k=12, ratio seul (2 % / 6 %)  -> DÉFAUT
  - thresholds.json           : dataset v0, k=6 + crack_mm (0,37 / 0,65)         -> V0_THRESHOLDS_PATH
"""
from __future__ import annotations

import json
import math
from collections import deque
from pathlib import Path
from statistics import median
from typing import Any, Deque, Dict, Hashable, Optional

import numpy as np

_DIR = Path(__file__).resolve().parent
DEFAULT_THRESHOLDS_PATH = _DIR / "thresholds_fog-0.2.0.json"
V0_THRESHOLDS_PATH = _DIR / "thresholds.json"


def load_thresholds(path: Path | str = DEFAULT_THRESHOLDS_PATH) -> Dict[str, Any]:
    thr = json.loads(Path(path).read_text(encoding="utf-8"))
    for k in ("window", "surveillance", "danger"):
        if k not in thr:
            raise ValueError(f"thresholds.json : clé manquante {k!r}")
    if int(thr["window"]) < 1:
        raise ValueError("window doit être >= 1")
    d, s = thr["danger"], thr["surveillance"]
    if not 0 < d["ratio_max"] < s["ratio_max"] < 1.5:
        raise ValueError("Il faut 0 < danger.ratio_max < surveillance.ratio_max")
    dc, sc = d.get("crack_mm_min"), s.get("crack_mm_min")
    if (dc is None) != (sc is None):
        raise ValueError("crack_mm_min doit être défini pour les deux états, ou pour aucun (null).")
    if dc is not None and not dc > sc:
        raise ValueError("danger.crack_mm_min doit être > surveillance.crack_mm_min")
    return thr


def state_from(ratio_med: float, crack_mm: float, thr: Dict[str, Any]) -> int:
    """Règle pure (sans historique) : renvoie 0, 1 ou 2."""
    d, s = thr["danger"], thr["surveillance"]
    dc, sc = d.get("crack_mm_min"), s.get("crack_mm_min")
    crack_ok = dc is not None and math.isfinite(float(crack_mm))
    if ratio_med <= d["ratio_max"] or (crack_ok and crack_mm >= dc):
        return 2
    if ratio_med <= s["ratio_max"] or (crack_ok and crack_mm >= sc):
        return 1
    return 0


class BaselineDetector:
    """Détecteur à état : un historique de ratios et un dernier état par clé (ex. séquence)."""

    def __init__(self, compensator=None, thresholds: Optional[Dict[str, Any]] = None):
        if compensator is None:
            from fog.temperature_compensation import load_default
            compensator = load_default()
        self.comp = compensator
        self.thr = thresholds if thresholds is not None else load_thresholds()
        self._hist: Dict[Hashable, Deque[float]] = {}
        self._last: Dict[Hashable, int] = {}

    @property
    def uses_crack(self) -> bool:
        return self.thr["danger"].get("crack_mm_min") is not None

    def reset(self, key: Hashable = None) -> None:
        if key is None:
            self._hist.clear()
            self._last.clear()
        else:
            self._hist.pop(key, None)
            self._last.pop(key, None)

    def update(self, key: Hashable, bldg: str, t_c: float, f_hz: float, crack_mm: float,
               valid: bool = True) -> int:
        """Traite une fenêtre et renvoie l'état (0, 1 ou 2)."""
        if not valid:
            return self._last.get(key, 0)
        names = (("t_c", t_c), ("f_hz", f_hz)) + ((("crack_mm", crack_mm),) if self.uses_crack else ())
        for name, v in names:
            if not math.isfinite(float(v)):
                raise ValueError(f"{name} doit être fini (reçu {v!r}) ; marquer la fenêtre non valide.")
        ratio = self.comp.ratio(float(t_c), float(f_hz), bldg)
        h = self._hist.setdefault(key, deque(maxlen=int(self.thr["window"])))
        h.append(ratio)
        state = state_from(median(h), float(crack_mm), self.thr)
        self._last[key] = state
        return state

    def run_frame(self, df, valid) -> np.ndarray:
        """Applique le détecteur à un tableau pandas trié par temps dans chaque séquence.

        `valid` : tableau booléen (True = fenêtre exploitable). Retourne un tableau d'états
        dans l'ordre des lignes de df. L'état est remis à zéro pour chaque séquence.
        """
        valid = np.asarray(valid, dtype=bool)
        if len(valid) != len(df):
            raise ValueError("valid et df doivent avoir la même longueur.")
        self.reset()
        out = np.zeros(len(df), dtype=int)
        pos = {idx: i for i, idx in enumerate(df.index)}
        for _, g in df.groupby("seq_id", sort=False):
            g = g.sort_values("ts_ms")
            for idx, row in g.iterrows():
                i = pos[idx]
                out[i] = self.update(row["seq_id"], str(row["bldg"]), row["t_c"], row["f_hz"],
                                     row["crack_mm"], bool(valid[i]))
        return out