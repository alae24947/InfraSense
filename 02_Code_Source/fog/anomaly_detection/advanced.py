"""MAR-7 : modèle avancé de dérive = régression logistique multinomiale, inférence en numpy seul.

Le modèle est appris avec scikit-learn puis sauvegardé en JSON lisible (pas de pickle) : le Fog n'a pas
besoin de scikit-learn pour s'en servir. Sorties : probabilités des états [Normal, Surveillance, Danger].

Versions (J2, 4 déc.) :
  - drift_fog-0.2.0.json : dataset v1, 4 indicateurs multi-échelle (features.ALL_FEATURES_V2), seuil de
    décision Danger réglé en CV sur train -> MODÈLE PAR DÉFAUT du service Fog.
  - drift_fog-0.1.0.json : dataset v0, 5 indicateurs historiques (features.FEATURES) -> V0_MODEL_PATH,
    conservé car l'export int8 de l'Edge (ia/quantization) en dépend.

La liste ordonnée des indicateurs est enregistrée DANS le JSON : le service construit le vecteur d'entrée
par nom, jamais par position supposée.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from .features import ALL_FEATURES_V2, FEATURES

SCHEMA = 1
MODEL_VERSION = "fog-0.2.0"
_MODEL_DIR = Path(__file__).resolve().parent / "model"
DEFAULT_MODEL_PATH = _MODEL_DIR / f"drift_{MODEL_VERSION}.json"
V0_MODEL_PATH = _MODEL_DIR / "drift_fog-0.1.0.json"
KNOWN_FEATURES = set(FEATURES) | set(ALL_FEATURES_V2)


class DriftModel:
    def __init__(self, mean, scale, coef, intercept, card: Optional[Dict[str, Any]] = None,
                 features: Optional[Sequence[str]] = None, tau_danger: Optional[float] = None):
        self.features: List[str] = list(features) if features is not None else list(FEATURES)
        self.mean = np.asarray(mean, dtype=float)
        self.scale = np.asarray(scale, dtype=float)
        self.coef = np.asarray(coef, dtype=float)            # (3 classes, n_features)
        self.intercept = np.asarray(intercept, dtype=float)  # (3,)
        self.card = dict(card or {})
        self.tau_danger = None if tau_danger is None else float(tau_danger)
        n = len(self.features)
        if n == 0 or len(set(self.features)) != n:
            raise ValueError("Liste d'indicateurs vide ou avec doublons.")
        unknown = [f for f in self.features if f not in KNOWN_FEATURES]
        if unknown:
            raise ValueError(f"Indicateurs inconnus : {unknown}")
        if set(self.features) == set(FEATURES) and self.features != FEATURES:
            # Modèle historique : FeatureTracker produit un vecteur dans CET ordre précis.
            raise ValueError(f"Ordre des indicateurs différent : {self.features} != {FEATURES}")
        if self.mean.shape != (n,) or self.scale.shape != (n,) or self.coef.shape != (3, n) or self.intercept.shape != (3,):
            raise ValueError("Dimensions du modèle incompatibles avec la liste d'indicateurs et 3 classes.")
        if not (self.scale > 0).all():
            raise ValueError("scale doit être strictement positif.")
        for a in (self.mean, self.scale, self.coef, self.intercept):
            if not np.isfinite(a).all():
                raise ValueError("Paramètres du modèle non finis.")
        if self.tau_danger is not None and not 0.0 < self.tau_danger < 1.0:
            raise ValueError("tau_danger doit être dans ]0, 1[.")

    @property
    def version(self) -> str:
        return str(self.card.get("version", "inconnue"))

    @property
    def is_legacy(self) -> bool:
        """True pour un modèle à 5 indicateurs historiques (FeatureTracker, fenêtre unique)."""
        return self.features == FEATURES

    @classmethod
    def from_sklearn(cls, pipeline, card=None, features: Optional[Sequence[str]] = None,
                     tau_danger: Optional[float] = None) -> "DriftModel":
        scaler, lr = pipeline.named_steps["standardscaler"], pipeline.named_steps["logisticregression"]
        if list(lr.classes_) != [0, 1, 2]:
            raise ValueError(f"classes_ attendues [0, 1, 2], obtenues {list(lr.classes_)}")
        return cls(scaler.mean_, scaler.scale_, lr.coef_, lr.intercept_, card, features, tau_danger)

    def vector(self, feats: Dict[str, float]) -> np.ndarray:
        """Construit le vecteur d'entrée par NOM à partir du dictionnaire du tracker."""
        missing = [f for f in self.features if f not in feats]
        if missing:
            raise KeyError(f"Indicateurs absents : {missing}")
        return np.array([feats[f] for f in self.features], dtype=float)

    def predict_proba(self, X) -> np.ndarray:
        X = np.asarray(X, dtype=float)
        single = X.ndim == 1
        X = np.atleast_2d(X)
        if X.ndim != 2 or X.shape[1] != len(self.features):
            raise ValueError(f"{len(self.features)} indicateurs attendus ({self.features}), reçu forme {X.shape}.")
        if not np.isfinite(X).all():
            raise ValueError("Les indicateurs contiennent des NaN ou des infinis.")
        z = ((X - self.mean) / self.scale) @ self.coef.T + self.intercept
        z -= z.max(axis=1, keepdims=True)  # stabilité numérique
        e = np.exp(z)
        p = e / e.sum(axis=1, keepdims=True)
        return p[0] if single else p

    def decide(self, proba) -> np.ndarray:
        """Règle de décision : Danger dès que P(Danger) >= tau_danger, sinon argmax(Normal, Surveillance).

        Sans tau_danger : argmax simple (comportement historique).
        """
        p = np.atleast_2d(np.asarray(proba, dtype=float))
        if self.tau_danger is None:
            out = p.argmax(axis=1)
        else:
            out = np.where(p[:, 2] >= self.tau_danger, 2, p[:, :2].argmax(axis=1))
        return out[0] if np.asarray(proba).ndim == 1 else out

    def predict(self, X) -> np.ndarray:
        return self.decide(self.predict_proba(X))

    def to_dict(self) -> Dict[str, Any]:
        d = {"schema": SCHEMA, "card": self.card, "features": self.features,
             "mean": self.mean.tolist(), "scale": self.scale.tolist(),
             "coef": self.coef.tolist(), "intercept": self.intercept.tolist()}
        if self.tau_danger is not None:
            d["tau_danger"] = self.tau_danger
        return d

    def save(self, path: Path | str = DEFAULT_MODEL_PATH) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return p

    @classmethod
    def load(cls, path: Path | str = DEFAULT_MODEL_PATH) -> "DriftModel":
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        if d.get("schema") != SCHEMA:
            raise ValueError(f"Schéma non supporté : {d.get('schema')!r}")
        if "features" not in d:
            raise ValueError("Le fichier modèle ne liste pas ses indicateurs.")
        return cls(d["mean"], d["scale"], d["coef"], d["intercept"], d.get("card"), d["features"], d.get("tau_danger"))
