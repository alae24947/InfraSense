"""MAR-7 : interface d'inférence du Fog = fonction `infer()` du contrat (utilisée par Kaouther).

Rôle : à chaque fenêtre reçue d'un nœud Edge (message MQTT décodé en dict), ce module
  1. vérifie que la fenêtre est exploitable (choc ou panne capteur => f_hz non fiable) ;
  2. calcule les indicateurs de dérive (compensation en température + historique glissant causal) ;
  3. renvoie l'état structurel (0 Normal, 1 Surveillance, 2 Danger) du modèle avancé, avec l'état de
     la baseline à seuils en parallèle (comparaison / secours).

Configuration par défaut (J2, fog-0.2.0, dataset v1) :
  compensation_v1.json + drift_fog-0.2.0.json (régression logistique, médianes 4/12/24 + tendance,
  seuil de décision Danger) + thresholds_fog-0.2.0.json (baseline k=12, ratio 0,98 / 0,94).
  Les modèles v0 restent chargeables explicitement (V0_* dans chaque module).

Règles :
  - fenêtre non valide : on NE recalcule PAS l'état, on renvoie le dernier état connu avec stale=True
    et stale_count = nombre de fenêtres non valides consécutives (à surveiller côté service) ;
  - les drapeaux `shock` / `fault` envoyés par l'Edge ne peuvent qu'AJOUTER une invalidité : ils ne
    désactivent jamais les contrôles physiques du Fog (un message corrompu avec fault=False et f_hz=0
    produisait sinon un faux Danger) ;
  - une clé (node_id, sinon seq_id, sinon le bâtiment) = un historique indépendant ;
  - f_healthy_hz, regime et state_label ne sont JAMAIS lus ici ;
  - non thread-safe (une boucle MQTT paho = un seul fil : OK). L'historique est en mémoire : il est perdu
    si le service redémarre ; `warmup=True` tant que moins de 12 fenêtres valides ont été vues.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Mapping, Optional

from .advanced import DEFAULT_MODEL_PATH, DriftModel
from .baseline import BaselineDetector, load_thresholds
from .features import FEATURES, FeatureTracker, MultiScaleTracker

STATE_NAMES = {0: "Normal", 1: "Surveillance", 2: "Danger"}

# Règles de validité (MAR-1, §4). Le nœud Edge applique les mêmes ; le Fog les re-vérifie
# par prudence (un message peut être corrompu).
VALIDITY: Dict[str, float] = {
    "crack_mm_fault_low": 0.05,    # fissure <= 0,05 mm : capteur déconnecté
    "crack_mm_fault_high": 4.95,   # jauge 0-5 mm (schéma dataset v2, PROVISOIRE) : >= 4,95 mm = butée haute, capteur saturé
                                   # (v0/v1 utilisaient 11,9 mm ; les butées v1 étaient déjà au-delà, aucun effet sur v1)
    "f_hz_min": 5.0,               # fréquence hors [5 ; 12] Hz : physiquement impossible ici
    "f_hz_max": 12.0,
    "shock_peak_g": 0.05,          # choc : peak >= 0,05 g
    "shock_crest": 6.5,            # ou (crest >= 6,5 et rms >= 0,008 g)
    "shock_rms_g": 0.008,
}


def _num(v) -> Optional[float]:
    """float fini, ou None si absent / non numérique / NaN / inf (un message JSON peut contenir null ou du texte)."""
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _flag(v) -> bool:
    """Drapeau Edge -> bool. Accepte True/False, 0/1, "true"/"false". Inconnu -> False (le Fog vérifie de toute façon)."""
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "oui")
    try:
        return bool(v) and not (isinstance(v, float) and math.isnan(v))
    except Exception:
        return False


def check_validity(t_c, f_hz, crack_mm, rms_g=None, peak_g=None, crest=None,
                   shock: Optional[bool] = None, fault: Optional[bool] = None,
                   rules: Optional[Mapping[str, float]] = None) -> Optional[str]:
    """None si la fenêtre est exploitable, sinon 'non_finite', 'sensor_fault' ou 'shock'.

    `shock` / `fault` : drapeaux calculés par l'Edge. Ils s'AJOUTENT aux contrôles du Fog (OU logique) :
    fault=True invalide la fenêtre, fault=False ne la valide pas si le Fog voit une panne.
    """
    r = {**VALIDITY, **(rules or {})}
    t, f, c = _num(t_c), _num(f_hz), _num(crack_mm)
    if t is None or f is None or c is None:
        return "non_finite"
    opt = {"rms_g": rms_g, "peak_g": peak_g, "crest": crest}
    vals = {k: _num(v) for k, v in opt.items()}
    if any(opt[k] is not None and vals[k] is None for k in opt):    # champ présent mais NaN / texte
        return "non_finite"
    fault_fog = (c <= r["crack_mm_fault_low"] or c >= r["crack_mm_fault_high"]
                 or f < r["f_hz_min"] or f > r["f_hz_max"])
    if fault_fog or (fault is not None and _flag(fault)):
        return "sensor_fault"
    shock_fog = False
    if vals["peak_g"] is not None and vals["peak_g"] >= r["shock_peak_g"]:
        shock_fog = True
    if vals["crest"] is not None and vals["rms_g"] is not None and \
            vals["crest"] >= r["shock_crest"] and vals["rms_g"] >= r["shock_rms_g"]:
        shock_fog = True
    if shock_fog or (shock is not None and _flag(shock)):
        return "shock"
    return None


def normalize_bldg(bldg) -> str:
    """'b1', 'B1', ' building1 ' -> 'building1' (même convention que ia/datasets/loader.py)."""
    s = str(bldg).strip()
    low = s.lower()
    if low.startswith("b") and low[1:].isdigit():
        return f"building{low[1:]}"
    return s


class FogInference:
    """Moteur d'inférence à état (un historique par clé)."""

    def __init__(self, compensator=None, model="default", thresholds: Optional[Dict[str, Any]] = None,
                 validity: Optional[Mapping[str, float]] = None, safety_fusion: bool = False):
        """safety_fusion=True : état = max(modèle avancé, baseline). Option « sécurité » : en CV sur train,
        Danger manqué 5,3 % -> 3,7 % pour +0,25 pt de fausses alarmes (j2_selection.json). Désactivée par défaut."""
        if compensator is None:
            from fog.temperature_compensation import load_default
            compensator = load_default()
        self.comp = compensator
        self.thr = thresholds if thresholds is not None else load_thresholds()
        self.validity = {**VALIDITY, **(validity or {})}
        if isinstance(model, str) and model == "default":
            model = DriftModel.load(DEFAULT_MODEL_PATH) if DEFAULT_MODEL_PATH.exists() else None
        self.model: Optional[DriftModel] = model  # None => secours : baseline seule
        self.model_version = self.model.version if self.model is not None else "baseline"
        self.safety_fusion = bool(safety_fusion)
        if self.model is not None and self.model.is_legacy:
            # Modèle v0 à 5 indicateurs : fenêtre unique = celle de la baseline (comportement historique).
            self._tracker = FeatureTracker(compensator, window=int(self.thr["window"]))
            self.warmup_windows = int(self.thr["window"])
        else:
            self._tracker = MultiScaleTracker(compensator)
            self.warmup_windows = self._tracker.scales[1]
        self._baseline = BaselineDetector(compensator, self.thr)
        self._last: Dict[Any, int] = {}
        self._stale: Dict[Any, int] = {}
        self._nvalid: Dict[Any, int] = {}

    def reset(self, key=None) -> None:
        """Oublie l'historique d'une clé (ex. capteur remplacé) ou de toutes les clés."""
        self._tracker.reset(key) if key is not None else self._tracker.reset()
        self._baseline.reset(key)
        for d in (self._last, self._stale, self._nvalid):
            d.clear() if key is None else d.pop(key, None)

    def _features(self, key, bldg: str, t_c: float, f_hz: float, crack_mm: float):
        if isinstance(self._tracker, FeatureTracker):
            x = self._tracker.update(key, bldg, t_c, f_hz, crack_mm)
            return dict(zip(FEATURES, x.tolist())), x
        d = self._tracker.update(key, bldg, t_c, f_hz, crack_mm)
        return d, (self.model.vector(d) if self.model is not None else None)

    def infer(self, key, bldg: str, t_c: float, f_hz: float, crack_mm: float,
              rms_g=None, peak_g=None, crest=None,
              shock: Optional[bool] = None, fault: Optional[bool] = None) -> Dict[str, Any]:
        """Traite une fenêtre. Lève KeyError si le bâtiment est inconnu, sans modifier l'état."""
        bldg = normalize_bldg(bldg)
        reason = check_validity(t_c, f_hz, crack_mm, rms_g, peak_g, crest, shock, fault, self.validity)
        if reason is not None:
            self.comp._coef(bldg)                                     # bâtiment inconnu -> KeyError, même ici
            state = self._last.get(key, 0)
            self._stale[key] = self._stale.get(key, 0) + 1
            base = self._baseline.update(key, bldg, 0.0, 0.0, 0.0, valid=False)
            return {"key": key, "valid": False, "invalid_reason": reason, "stale": True,
                    "stale_count": self._stale[key], "warmup": self._nvalid.get(key, 0) < self.warmup_windows,
                    "state": state, "state_name": STATE_NAMES[state], "source": "stale",
                    "baseline_state": base, "ratio": None, "ratio_med": None, "proba": None,
                    "t_extrapolated": None, "model_version": self.model_version}

        t_c, f_hz, crack_mm = float(t_c), float(f_hz), float(crack_mm)
        feats, x = self._features(key, bldg, t_c, f_hz, crack_mm)    # peut lever ; rien n'est modifié avant
        base = self._baseline.update(key, bldg, t_c, f_hz, crack_mm, valid=True)
        if self.model is not None:
            proba = self.model.predict_proba(x)
            state, source, proba_out = int(self.model.decide(proba)), "advanced", [float(p) for p in proba]
            if self.safety_fusion and int(base) > state:
                state, source = int(base), "baseline_fusion"
        else:
            state, source, proba_out = int(base), "baseline", None
        self._last[key] = state
        self._stale[key] = 0
        self._nvalid[key] = self._nvalid.get(key, 0) + 1
        ratio_med = feats.get("ratio_med12", feats.get("ratio_med"))
        return {"key": key, "valid": True, "invalid_reason": None, "stale": False, "stale_count": 0,
                "warmup": self._nvalid[key] < self.warmup_windows,
                "state": state, "state_name": STATE_NAMES[state], "source": source,
                "baseline_state": int(base), "ratio": float(feats["ratio_cur"]),
                "ratio_med": float(ratio_med), "proba": proba_out,
                "t_extrapolated": not self.comp.in_range(t_c, bldg, margin_c=2.0),
                "model_version": self.model_version}


# ---- interface du contrat : infer(message) -> dict ------------------------------------------
_engine: Optional[FogInference] = None
REQUIRED_FIELDS = ("bldg", "t_c", "f_hz", "crack_mm")


def get_engine() -> FogInference:
    global _engine
    if _engine is None:
        _engine = FogInference()
    return _engine


def reset_default() -> None:
    """Remet à zéro le moteur par défaut (tests, changement de modèle)."""
    global _engine
    _engine = None


def infer(msg: Mapping[str, Any], engine: Optional[FogInference] = None) -> Dict[str, Any]:
    """Point d'entrée pour le service Fog.

    msg (dict issu du JSON MQTT) : obligatoires bldg, t_c, f_hz, crack_mm (une valeur null/NaN rend la
    fenêtre non valide, sans exception) ; optionnels rms_g, peak_g, crest, shock, fault, ts_ms, et la
    clé d'historique node_id (sinon seq_id, sinon le bâtiment : jamais un historique commun à deux bâtiments).
    Lève KeyError si un champ obligatoire manque ou si le bâtiment est inconnu.
    """
    missing = [k for k in REQUIRED_FIELDS if k not in msg]
    if missing:
        raise KeyError(f"champs manquants dans le message : {missing}")
    eng = engine if engine is not None else get_engine()
    bldg = normalize_bldg(msg["bldg"])
    key = msg.get("node_id")
    if key is None:
        key = msg.get("seq_id")
    if key is None:
        key = bldg
    out = eng.infer(key, bldg, msg["t_c"], msg["f_hz"], msg["crack_mm"],
                    rms_g=msg.get("rms_g"), peak_g=msg.get("peak_g"), crest=msg.get("crest"),
                    shock=msg.get("shock"), fault=msg.get("fault"))
    out["bldg"] = bldg
    out["ts"] = msg.get("ts_ms", msg.get("ts"))
    return out
