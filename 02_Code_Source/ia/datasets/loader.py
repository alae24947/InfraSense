"""Chargement des datasets (v0 et v1) PAR NOM de colonne, avec des noms canoniques internes.

Pourquoi ce module ? Alae peut renommer des colonnes entre deux versions (building/bldg, temp_c/t_c,
timestamp/ts_ms...). Tout le reste du projet n'utilise QUE les noms canoniques ci-dessous ; si un nom
change encore, on corrige un seul endroit : la table ALIASES.

Noms canoniques en sortie :
  seq_id, bldg ("building1", "building2"...), ts_ms (entier, millisecondes), t_c, crack_mm, rms_g,
  peak_g, crest, f_hz, state_label, shock_label, split, fault_type ("none" si pas de panne),
  + optionnelles : f_healthy_hz, d_true, rh, regime, fault_sensor
  + colonnes dérivées : has_fault (fault_type != "none") et oracle_flag (panne OU choc, vérité terrain).
Les colonnes f_healthy_hz, d_true, regime, labels, fault_type et oracle_flag ne sont JAMAIS des entrées de modèle.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

ALIASES: Dict[str, List[str]] = {
    "seq_id": ["seq_id"],
    "bldg": ["bldg", "building"],
    "ts_ms": ["ts_ms", "timestamp"],
    "t_c": ["t_c", "temp_c"],
    "crack_mm": ["crack_mm"],
    "rms_g": ["rms_g"],
    "peak_g": ["peak_g"],
    "crest": ["crest"],
    "f_hz": ["f_hz"],
    "state_label": ["state_label"],
    "shock_label": ["shock_label"],
    "split": ["split"],
    # optionnelles
    "f_healthy_hz": ["f_healthy_hz"],
    "d_true": ["d_true"],
    "rh": ["rh"],
    "regime": ["regime"],
    "fault_type": ["fault_type"],
    "fault_sensor": ["fault_sensor"],
    "sensor_fault": ["sensor_fault"],
}
REQUIRED = ["seq_id", "bldg", "ts_ms", "t_c", "crack_mm", "rms_g", "peak_g", "crest", "f_hz",
            "state_label", "shock_label", "split"]
NUMERIC = ["seq_id", "t_c", "crack_mm", "rms_g", "peak_g", "crest", "f_hz", "state_label", "shock_label"]
OPTIONAL_NUMERIC = ["f_healthy_hz", "d_true", "rh"]
REGIME_MAP = {"normal": "healthy", "healthy": "healthy", "crack": "crack_progression",
              "crack_progression": "crack_progression", "shock": "shock",
              "fault": "sensor_fault", "sensor_fault": "sensor_fault"}


class DatasetError(ValueError):
    """Le fichier ne respecte pas le schéma attendu."""


def sha256_short(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


def _rename_to_canonical(df: pd.DataFrame) -> pd.DataFrame:
    rename, seen = {}, set()
    for canon, names in ALIASES.items():
        found = [n for n in names if n in df.columns]
        if len(found) > 1:
            raise DatasetError(f"Colonne ambiguë pour '{canon}' : {found} présentes ensemble.")
        if found:
            rename[found[0]] = canon
            seen.add(canon)
    return df.rename(columns=rename)


def _building_name(v: str) -> str:
    m = re.fullmatch(r"b(\d+)", str(v).strip().lower())
    return f"building{m.group(1)}" if m else str(v).strip()


def _to_ms(col: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(col):
        return col.astype("int64")
    dt = pd.to_datetime(col, errors="raise")
    return ((dt - pd.Timestamp("1970-01-01")) // pd.Timedelta(milliseconds=1)).astype("int64")


def load_dataset(path: Path | str) -> pd.DataFrame:
    """Lit le CSV, vérifie le schéma, renvoie un DataFrame canonique trié par (seq_id, ts_ms)."""
    path = Path(path)
    if not path.exists():
        raise DatasetError(f"Fichier introuvable : {path}")
    # keep_default_na=False : la chaîne "none" (fault_type) ne doit jamais devenir une valeur manquante.
    raw = pd.read_csv(path, keep_default_na=False, na_values=[""], dtype={"fault_type": str, "fault_sensor": str})
    df = _rename_to_canonical(raw)

    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise DatasetError(f"Colonnes obligatoires absentes : {missing}. Colonnes lues : {list(raw.columns)}")

    for c in NUMERIC + [c for c in OPTIONAL_NUMERIC if c in df.columns]:
        df[c] = pd.to_numeric(df[c], errors="raise")
    df["ts_ms"] = _to_ms(df["ts_ms"])
    df["bldg"] = df["bldg"].map(_building_name)
    df["split"] = df["split"].astype(str).str.strip().str.lower()

    if "regime" in df.columns:
        unknown = sorted(set(df["regime"]) - set(REGIME_MAP))
        if unknown:
            raise DatasetError(f"Valeurs de regime inconnues : {unknown}. Ajouter dans REGIME_MAP.")
        df["regime"] = df["regime"].map(REGIME_MAP)

    # panne : fault_type prioritaire ; sinon colonne sensor_fault ; sinon régime (v0) ; sinon aucune.
    if "fault_type" not in df.columns:
        if "sensor_fault" in df.columns:
            df["fault_type"] = np.where(pd.to_numeric(df["sensor_fault"]) == 1, "unspecified", "none")
        elif "regime" in df.columns:
            df["fault_type"] = np.where(df["regime"] == "sensor_fault", "unspecified", "none")
        else:
            df["fault_type"] = "none"
    df["fault_type"] = df["fault_type"].astype(str).str.strip().str.lower()
    if "fault_sensor" not in df.columns:
        df["fault_sensor"] = "none"
    df = df.drop(columns=[c for c in ("sensor_fault",) if c in df.columns])

    # --- contrôles ---
    num_cols = NUMERIC + [c for c in OPTIONAL_NUMERIC if c in df.columns]
    nan_cols = [c for c in num_cols if df[c].isna().any()]
    if nan_cols:
        raise DatasetError(f"Valeurs manquantes dans : {nan_cols}")
    num = df[num_cols].to_numpy(dtype=float)
    if not np.isfinite(num).all():
        raise DatasetError("Valeurs infinies dans les colonnes numériques.")
    if not set(df["state_label"]) <= {0, 1, 2}:
        raise DatasetError(f"state_label hors {{0,1,2}} : {sorted(set(df['state_label']))}")
    if not set(df["shock_label"]) <= {0, 1}:
        raise DatasetError(f"shock_label hors {{0,1}} : {sorted(set(df['shock_label']))}")
    if not set(df["split"]) <= {"train", "val", "test"}:
        raise DatasetError(f"split inconnu : {sorted(set(df['split']))}")
    if (df.groupby("seq_id")["split"].nunique() > 1).any():
        raise DatasetError("Au moins une séquence est présente dans plusieurs splits (fuite).")
    if (df.groupby("seq_id")["bldg"].nunique() > 1).any():
        raise DatasetError("Au moins une séquence mélange plusieurs bâtiments.")
    if df.duplicated(["seq_id", "ts_ms"]).any():
        raise DatasetError("Horodatages en double dans une même séquence.")

    df = df.sort_values(["seq_id", "ts_ms"], kind="stable").reset_index(drop=True)
    df["has_fault"] = df["fault_type"] != "none"
    df["oracle_flag"] = df["has_fault"] | (df["shock_label"] == 1)
    df.attrs["source"] = path.name
    df.attrs["sha256"] = sha256_short(path)

    first = [c for c in REQUIRED if c in df.columns]
    rest = [c for c in df.columns if c not in first]
    return df[first + rest]