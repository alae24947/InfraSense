"""Single loader for the InfraSense datasets (v1, v2, v3). Use it in training/evaluation instead of pd.read_csv.

    import dataset_io as dio
    df = dio.load("v2")                       # validated against 04_Donnees/dataset_v2_schema.json
    df = dio.add_flags(df)                    # is_fault, is_flagged, is_damaged (label_rule.md section 3)
    X, y = dio.xy(df[df.split == "train"])    # model inputs selected BY NAME, never forbidden columns
    seqs = dio.load_sequences("v2")           # design metadata (variant, dmax, fault episodes): evaluation only
    df3 = dio.load("v3")                      # one row = one telemetry (10.24 s); "v3_avg4", "v3_alpha_pos" use the v3 schema

Validation (fails loudly with the list of problems): column names and order, vocabularies, label rule vs d_true,
fault_type/fault_sensor consistency, one split per sequence, value ranges of the gauge.
The schema JSON is the single source of truth for names, vocabularies and model inputs.
"""
import json
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]                 # repo root
DATA = ROOT / "04_Donnees"
D_SURVEILLANCE, D_DANGER = 0.02, 0.06                      # label_rule.md section 2 (same as gen_config)


def _paths(version):
    """Variants of a version ('v3_avg4', 'v3_alpha_pos') have their own CSVs and share the schema of the version."""
    base = version.split("_")[0]
    return DATA / f"dataset_{version}.csv", DATA / f"dataset_{base}_schema.json", DATA / f"dataset_{version}_sequences.csv"


def schema(version="v2"):
    return json.loads(_paths(version)[1].read_text(encoding="utf-8"))


def model_inputs(version="v2", with_crack=True):
    cols = list(schema(version)["model_inputs_default"])
    return cols if with_crack else [c for c in cols if c != "crack_mm"]


def validate(df, sch):
    err = []
    names = [c["name"] for c in sch["columns"]]
    if list(df.columns) != names:
        err.append(f"columns differ from schema: {list(df.columns)} != {names}")
    else:
        for c in sch["columns"]:
            if "values" in c:
                bad = set(df[c["name"]].unique()) - set(c["values"])
                if bad: err.append(f"{c['name']}: unexpected values {sorted(map(str, bad))}")
            if "valid_range" in c:
                lo, hi = c["valid_range"]
                if not df[c["name"]].between(lo, hi).all(): err.append(f"{c['name']}: values outside {c['valid_range']}")
        exp = np.where(df.d_true >= D_DANGER, 2, np.where(df.d_true >= D_SURVEILLANCE, 1, 0))
        if (df.state_label.to_numpy() != exp).any(): err.append("state_label does not follow the rule on d_true")
        if ((df.fault_type == "none") != (df.fault_sensor == "none")).any(): err.append("fault_type / fault_sensor inconsistent")
        if (df.groupby("seq_id").split.nunique() > 1).any(): err.append("a sequence spans two splits")
        forb = set(sch["forbidden_inputs"]) & set(sch["model_inputs_default"])
        if forb: err.append(f"schema lists forbidden columns as inputs: {sorted(forb)}")
    if err:
        raise ValueError("dataset does not match its schema:\n  - " + "\n  - ".join(err))
    return df


def load(version="v2", path=None):
    csv, sch_path, _ = _paths(version)
    df = pd.read_csv(path or csv, keep_default_na=False, na_values=[""])
    return validate(df, json.loads(sch_path.read_text(encoding="utf-8")))


def load_sequences(version="v2", path=None):
    """v2 and v3: one row per sequence. fault_episodes = 'type@first-last;...' (row index inside the sequence)."""
    sq = pd.read_csv(path or _paths(version)[2], keep_default_na=False)
    return sq


FLAG_MPU, FLAG_DHT, FLAG_OVF, FLAG_SHOCK = 1, 2, 8, 16                  # contract common.schema.json
DEVICE_INVALID_MASK = FLAG_MPU | FLAG_DHT | FLAG_OVF | FLAG_SHOCK         # same gate as fog/anomaly_detection/fog_engine.py


def add_flags(df):
    """label_rule.md section 3. is_flagged = windows the Fog must not use for the structural decision (truth).
    v3 only: device_invalid = what the live Fog can see (flags + f_hz = 0 + no temperature), protocol (b)."""
    out = df.copy()
    out["is_fault"] = out.fault_type != "none"
    out["is_flagged"] = out.is_fault | (out.shock_label == 1)
    out["is_damaged"] = out.state_label > 0
    if "flags" in out.columns:
        out["device_invalid"] = ((out["flags"] & DEVICE_INVALID_MASK) != 0) | (out.f_hz <= 0) | out.t_c.isna()
    return out


def xy(df, version="v2", with_crack=True, target="state_label"):
    cols = model_inputs(version, with_crack)
    forb = set(schema(version)["forbidden_inputs"]) & set(cols)
    assert not forb, f"forbidden inputs requested: {forb}"
    return df[cols].to_numpy(dtype=float), df[target].to_numpy()
