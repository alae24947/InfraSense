"""MAR-2 : compensation en température de la fréquence modale.

Idée (hypothèse H1) : la fréquence propre d'un bâtiment sain varie avec la
température. On apprend, PAR BÂTIMENT, la droite  f_attendue = a * T + b  sur
des données saines d'entraînement. Pour une nouvelle mesure :

    resid_hz = f_hz - f_attendue(T)      (résidu en Hz)
    ratio    = f_hz / f_attendue(T)      (1.0 = sain ; < 1 = fréquence en baisse)

Dépendance d'exécution : numpy uniquement (le Fog et le Cloud peuvent l'importer
sans scikit-learn). Le modèle est sauvegardé en JSON lisible (pas de pickle).

Règle anti-fuite : ce module n'utilise JAMAIS la colonne f_healthy_hz.

Versions de modèle (J2, 4 déc.) :
  - compensation_v1.json        (fog-0.2.0-v1) : dataset v1, ajustement robuste + portes -> MODÈLE PAR DÉFAUT
  - compensation_fog-0.1.0.json (v0)           : conservé pour reproduire les résultats v0 (V0_MODEL_PATH)
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple

import numpy as np

SCHEMA = 1
MODEL_VERSION = "fog-0.2.0"
_MODEL_DIR = Path(__file__).resolve().parent / "model"
DEFAULT_MODEL_PATH = _MODEL_DIR / "compensation_v1.json"        # dataset v1 (robuste) : utilisé par compensate()/infer()
V0_MODEL_PATH = _MODEL_DIR / "compensation_fog-0.1.0.json"      # dataset v0 : reproductibilité des résultats v0
FEATURES = ["bldg", "t_c"]  # entrées du modèle (pour la fiche modèle)


@dataclass(frozen=True)
class LinearCoef:
    """Droite f = slope * T + intercept pour un bâtiment."""

    slope_hz_per_c: float
    intercept_hz: float
    n_train: int
    r2_train: float
    t_min_c: float
    t_max_c: float
    n_rejected: int = 0   # lignes écartées comme aberrantes (ajustement robuste) ; 0 pour l'ajustement classique

    def expected(self, t_c: float) -> float:
        return self.slope_hz_per_c * t_c + self.intercept_hz

    def in_range(self, t_c: float, margin_c: float = 0.0) -> bool:
        """True si t_c est dans la plage de température vue à l'entraînement (± margin_c)."""
        return (self.t_min_c - margin_c) <= t_c <= (self.t_max_c + margin_c)


class TemperatureCompensator:
    """Un modèle linéaire f(T) par bâtiment."""

    def __init__(self, coefs: Mapping[str, LinearCoef], card: Optional[Dict[str, Any]] = None):
        if not coefs:
            raise ValueError("Aucun bâtiment dans le modèle.")
        for name, c in coefs.items():
            vals = (c.slope_hz_per_c, c.intercept_hz, c.t_min_c, c.t_max_c)
            if not all(math.isfinite(float(v)) for v in vals):
                raise ValueError(f"{name}: coefficients non finis.")
            if c.t_max_c < c.t_min_c:
                raise ValueError(f"{name}: t_min_c > t_max_c.")
            if c.expected(c.t_min_c) <= 0 or c.expected(c.t_max_c) <= 0:
                raise ValueError(f"{name}: fréquence attendue <= 0 dans la plage d'entraînement.")
        self.coefs: Dict[str, LinearCoef] = dict(coefs)
        self.card: Dict[str, Any] = dict(card or {})

    # ------------------------------------------------------------ apprentissage
    @classmethod
    def fit(cls, t_c, f_hz, bldg, min_rows: int = 20, min_t_range_c: float = 3.0,
            robust: bool = False, clip_sigma: float = 3.0, max_iter: int = 10) -> "TemperatureCompensator":
        """Ajuste une droite par bâtiment. À appeler UNIQUEMENT avec des données saines du split train.

        robust=False : moindres carrés ordinaires (comportement historique, dataset v0).
        robust=True  : écrêtage itératif. À chaque tour on ajuste la droite, on calcule l'écart relatif
        f/f_ajustée - 1, on estime sa dispersion par la MAD (écart absolu médian x 1,4826, insensible aux
        aberrantes) et on écarte les lignes à plus de `clip_sigma` dispersions. Utile quand la FFT choisit parfois
        un mauvais pic (dataset v1) : sinon quelques points très faux faussent la pente.
        """
        if clip_sigma <= 0 or max_iter < 1:
            raise ValueError("clip_sigma doit être > 0 et max_iter >= 1.")
        t = np.asarray(t_c, dtype=float)
        f = np.asarray(f_hz, dtype=float)
        b = np.asarray(bldg)
        if not (len(t) == len(f) == len(b)):
            raise ValueError("t_c, f_hz et bldg doivent avoir la même longueur.")
        if not (np.isfinite(t).all() and np.isfinite(f).all()):
            raise ValueError("t_c / f_hz contiennent des NaN ou des infinis.")
        coefs: Dict[str, LinearCoef] = {}
        for name in sorted(set(b.tolist())):
            m = b == name
            tt, ff = t[m], f[m]
            if len(tt) < min_rows:
                raise ValueError(f"{name}: {len(tt)} lignes < {min_rows} (trop peu pour ajuster).")
            if float(tt.max() - tt.min()) < min_t_range_c:
                raise ValueError(f"{name}: plage de température trop étroite pour estimer une pente.")
            keep = np.ones(len(tt), dtype=bool)
            if robust:
                for _ in range(max_iter):
                    slope, intercept = np.polyfit(tt[keep], ff[keep], 1)
                    pred = slope * tt + intercept
                    if not np.all(pred > 0):
                        raise ValueError(f"{name}: fréquence ajustée <= 0 (données incohérentes).")
                    rel = ff / pred - 1.0
                    med = float(np.median(rel[keep]))
                    sigma = 1.4826 * float(np.median(np.abs(rel[keep] - med)))
                    if sigma == 0.0:
                        break
                    new_keep = np.abs(rel - med) <= clip_sigma * sigma
                    if int(new_keep.sum()) < min_rows:
                        raise ValueError(f"{name}: trop de lignes rejetées ({int((~new_keep).sum())}).")
                    if np.array_equal(new_keep, keep):
                        break
                    keep = new_keep
                if float(tt[keep].max() - tt[keep].min()) < min_t_range_c:
                    raise ValueError(f"{name}: plage de température trop étroite après rejet des aberrantes.")
            slope, intercept = np.polyfit(tt[keep], ff[keep], 1)
            pred = slope * tt[keep] + intercept
            ss_res = float(np.sum((ff[keep] - pred) ** 2))
            ss_tot = float(np.sum((ff[keep] - ff[keep].mean()) ** 2))
            r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
            coefs[name] = LinearCoef(float(slope), float(intercept), int(keep.sum()), float(r2),
                                     float(tt[keep].min()), float(tt[keep].max()), int((~keep).sum()))
        return cls(coefs)
    # ---------------------------------------------------------------- inférence
    def _coef(self, bldg: Optional[str]) -> LinearCoef:
        if bldg is None:
            if len(self.coefs) == 1:
                return next(iter(self.coefs.values()))
            raise ValueError("bldg est obligatoire : le modèle a un jeu de coefficients par bâtiment.")
        if bldg not in self.coefs:
            raise KeyError(f"Bâtiment inconnu : {bldg!r} (connus : {sorted(self.coefs)}). "
                           "Un nouveau bâtiment doit d'abord être appris (Cloud, MAR-8).")
        return self.coefs[bldg]

    def compensate(self, t_c: float, f_hz: float, bldg: Optional[str] = None) -> Tuple[float, float]:
        """Retourne (f_exp_hz, resid_hz)."""
        t_c, f_hz = float(t_c), float(f_hz)          # accepte aussi int / numpy / chaîne numérique
        if not (math.isfinite(t_c) and math.isfinite(f_hz)):
            raise ValueError("t_c et f_hz doivent être finis.")
        f_exp = self._coef(bldg).expected(t_c)
        if not f_exp > 0:
            # Possible seulement très loin de la plage d'entraînement (ex. T aberrante) : le ratio n'a plus de sens.
            raise ValueError(f"Fréquence attendue <= 0 à T={t_c} °C (température hors domaine).")
        return f_exp, f_hz - f_exp

    def ratio(self, t_c: float, f_hz: float, bldg: Optional[str] = None) -> float:
        """f_hz / f_attendue(T) = 1 + resid_hz / f_attendue(T)."""
        f_exp, _ = self.compensate(t_c, f_hz, bldg)
        return float(f_hz) / f_exp

    def in_range(self, t_c: float, bldg: Optional[str] = None, margin_c: float = 0.0) -> bool:
        """La température est-elle dans la plage d'entraînement de ce bâtiment ? (sinon : extrapolation)."""
        return self._coef(bldg).in_range(float(t_c), margin_c)

    def compensate_frame(self, df):
        """Version tableau (pandas) : ajoute f_exp_hz, resid_hz, ratio. Ne modifie pas df."""
        out = df.copy()
        bldg = out["bldg"].astype(str).to_numpy()
        t = out["t_c"].to_numpy(dtype=float)
        f_exp = np.full(len(out), np.nan)
        for b in np.unique(bldg):                      # vectorisé par bâtiment ; bâtiment inconnu -> KeyError
            c = self._coef(str(b))
            m = bldg == b
            f_exp[m] = c.slope_hz_per_c * t[m] + c.intercept_hz
        out["f_exp_hz"] = f_exp
        out["resid_hz"] = out["f_hz"].to_numpy(dtype=float) - f_exp
        out["ratio"] = out["f_hz"].to_numpy(dtype=float) / f_exp
        return out

    # ------------------------------------------------------------ sauvegarde JSON
    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema": SCHEMA,
            "card": self.card,
            "coefs": {b: asdict(c) for b, c in self.coefs.items()},
        }

    def save(self, path: Path | str = DEFAULT_MODEL_PATH) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return p

    @classmethod
    def load(cls, path: Path | str = DEFAULT_MODEL_PATH) -> "TemperatureCompensator":
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        if d.get("schema") != SCHEMA:
            raise ValueError(f"Schéma de modèle non supporté : {d.get('schema')!r}")
        coefs = {b: LinearCoef(**c) for b, c in d["coefs"].items()}
        return cls(coefs, d.get("card"))


def make_card(train_id: str, metrics: Dict[str, Any]) -> Dict[str, Any]:
    """Fiche modèle (contrat : nom, version, features, données d'entraînement, métriques)."""
    return {
        "name": "temperature_compensation",
        "version": MODEL_VERSION,
        "type": "linear_regression_per_building",
        "features": FEATURES,
        "target": "f_hz (bâtiment sain)",
        "training_data": train_id,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "metrics": metrics,
        "note": "f_healthy_hz jamais utilisée en entrée ; métriques calculées sur le split val.",
    }


# ---- interface du contrat : compensate(t_c, f_hz) -> (f_exp_hz, resid_hz) -----
_default: Optional[TemperatureCompensator] = None


def load_default() -> TemperatureCompensator:
    """Modèle par défaut (DEFAULT_MODEL_PATH), chargé une seule fois."""
    global _default
    if _default is None:
        _default = TemperatureCompensator.load(DEFAULT_MODEL_PATH)
    return _default


def reset_default() -> None:
    """Oublie le modèle en cache (après ré-entraînement ou dans les tests)."""
    global _default
    _default = None


def compensate(t_c: float, f_hz: float, bldg: Optional[str] = None) -> Tuple[float, float]:
    """Fonction appelée par le service Fog (Kaouther). `bldg` est ajouté au contrat."""
    return load_default().compensate(t_c, f_hz, bldg)