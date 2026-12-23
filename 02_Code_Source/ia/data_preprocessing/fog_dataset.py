"""Data loader and splits for the Fog structural-state model (Jalon 3 task D3, preparation part).
The modelling role's part (training, selection on validation, one test score) starts from here:

    import fog_dataset as fd
    tab = fd.build("v3")                              # one row per telemetry: features + labels + subsets
    X, y = fd.xy(fd.rows(tab, "train"))               # model input in fd.FEATURES order, y = state_label
    Xv, yv = fd.xy(fd.rows(tab, "val"), with_crack=False)   # ablation without crack_mm (label_rule.md 4.8)
    fd.subset(tab, "val", "benign_crack")             # H1 subset; "no_crack_gauge" = recall subset

Method (fixed before any model is trained):
  - Features: fog/anomaly_detection/fog_features.py, the SAME code as the live Fog. Each dataset row is replayed as the
    telemetry message it is (dataset v3 = one row per telemetry), causally, inside its sequence: the history is reset
    at each sequence because sequences are separate time fragments (days apart).
  - Temperature compensation: fitted on TRAIN rows only (fog_aggregation_study.compensation, as fit_compensation.py).
  - Gate: "device" (default) = the flags the Fog really receives, protocol (b) of label_rule.md;
          "truth"  = is_flagged from the labels, protocol (a).
  - Rows kept for fitting and scoring (label_rule.md 4.5-4.6): `ready` (K valid windows exist) and not `is_fault`
    (a faulty sensor gives no structural information). Shock rows are kept: the live Fog sees them.
  - Splits: the dataset's chronological `split` column, never a re-split.
"""
import sys
from pathlib import Path
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
CODE = HERE.parents[1]
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(CODE / "fog" / "anomaly_detection")); sys.path.insert(0, str(HERE.parent / "evaluation"))
import dataset_io as dio                                 # noqa: E402
import fog_features as ff                                # noqa: E402
from fog_aggregation_study import compensation as _fit   # noqa: E402

FEATURES = ff.FEATURE_NAMES
KEY_COLUMNS = ["seq_id", "bldg", "ts_ms", "split", "regime", "variant", "state_label", "d_true",
               "is_fault", "is_flagged", "device_invalid", "n_valid", "ready"]


def fit_compensation(df):
    """Compensation dict (compensation_v*.json format) fitted on the train rows of df."""
    fit = _fit(dio.add_flags(df)[df.split == "train"] if "is_flagged" not in df else df[df.split == "train"])
    return {"schema": 1, "model": "f_exp(T) = a + b*T (Hz, degC)", "source": "train split, 3-MAD",
            "thresholds": {"d_surveillance": dio.D_SURVEILLANCE, "d_danger": dio.D_DANGER},
            "buildings": {b: {"a": float(c[1]), "b": float(c[0]), "f20_hz": float(c[1] + 20 * c[0])} for b, c in fit.items()}}


def features(df, comp, k=ff.DEFAULT_K, l_slope=ff.DEFAULT_L, gate="device"):
    """Feature table for every row of df (v3 columns), in df's order."""
    assert gate in ("device", "truth")
    hf = ff.HistoryFeatures(comp, k=k, l_slope=l_slope)
    out = []
    cols = ["seq_id", "bldg", "ts_ms", "t_c", "crack_mm", "f_hz", "flags", "is_flagged"]
    for sid, g in df[cols].groupby("seq_id", sort=False):
        hf.reset()
        for r in g.sort_values("ts_ms").to_dict("records"):
            r["t_c"] = None if pd.isna(r["t_c"]) else r["t_c"]
            r["crack_mm"] = None if pd.isna(r["crack_mm"]) else r["crack_mm"]
            f = hf.update(r, valid=None if gate == "device" else not r["is_flagged"])
            f = f or {**{n: np.nan for n in FEATURES}, "n_valid": 0, "ready": False}
            out.append({"_ts": r["ts_ms"], "_sid": sid, **f})
    t = pd.DataFrame(out)
    return t


def build(version="v3", comp=None, k=ff.DEFAULT_K, l_slope=ff.DEFAULT_L, gate="device", df=None):
    """One row per telemetry of the dataset: KEY_COLUMNS + FEATURES. comp=None fits the compensation on train."""
    df = dio.add_flags(df if df is not None else dio.load(version))
    assert "flags" in df.columns, "the Fog features need a telemetry dataset (v3): one row per telemetry"
    comp = comp or fit_compensation(df)
    sq = dio.load_sequences(version)[["seq_id", "variant"]]
    df = df.merge(sq, on="seq_id", how="left").sort_values(["seq_id", "ts_ms"], kind="stable").reset_index(drop=True)
    f = features(df, comp, k, l_slope, gate)
    assert (f["_sid"].to_numpy() == df.seq_id.to_numpy()).all() and (f["_ts"].to_numpy() == df.ts_ms.to_numpy()).all()
    keys = [c for c in KEY_COLUMNS if c in df.columns]           # dataset t_c is NOT kept: the feature t_c is
    tab = pd.concat([df[keys].reset_index(drop=True), f.drop(columns=["_ts", "_sid"])], axis=1)   # the last valid one
    assert not tab.columns.duplicated().any(), "duplicate column in the feature table"
    tab.attrs.update(version=version, compensation=comp, k=k, l_slope=l_slope, gate=gate,
                     features_version=ff.FEATURES_VERSION)
    return tab[KEY_COLUMNS + FEATURES]


def rows(tab, split, scoring=True):
    """Rows of one split. scoring=True keeps the rows used to fit and score: ready and not is_fault."""
    t = tab[tab.split == split]
    return t[t.ready & ~t.is_fault] if scoring else t


def subset(tab, split, variant):
    """label_rule.md 4.8 subsets: 'benign_crack' (H1 must stay low), 'no_crack_gauge' (recall must stay high)."""
    return rows(tab, split)[lambda t: t.variant == variant]


def xy(t, with_crack=True):
    names = ff.feature_names(with_crack)
    return t[names].to_numpy(dtype=float), t.state_label.to_numpy()


def rule_predict(t, comp):
    """Reference model (current Fog rule, DD-4): thresholds on d_med."""
    c = ff.Compensation(comp)
    return np.where(t.d_med >= c.d_danger, 2, np.where(t.d_med >= c.d_surveillance, 1, 0))


def scores(y, p):
    """Macro-F1 + per-class F1 (Normal, Surveillance, Danger) + H1 (false alarms on state 0)."""
    f1 = {}
    for k_, name in enumerate(("normal", "surveillance", "danger")):
        tp = int(((p == k_) & (y == k_)).sum()); fp = int(((p == k_) & (y != k_)).sum()); fn = int(((p != k_) & (y == k_)).sum())
        f1[name] = round(2 * tp / (2 * tp + fp + fn), 4) if tp + fp + fn else 1.0
    h1 = float((p[y == 0] > 0).mean()) if (y == 0).any() else 0.0
    return {"f1_macro": round(float(np.mean(list(f1.values()))), 4), "f1": f1, "h1": round(h1, 4),
            "recall_damaged": round(float((p[y > 0] > 0).mean()), 4) if (y > 0).any() else None, "n": int(len(y))}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Build the Fog feature table and print the reference rule on validation")
    ap.add_argument("--version", default="v3"); ap.add_argument("--gate", default="device", choices=["device", "truth"])
    a = ap.parse_args()
    tab = build(a.version, gate=a.gate)
    print(f"{a.version}: {len(tab)} telemetries, features {FEATURES} ({ff.FEATURES_VERSION}, K={tab.attrs['k']}, L={tab.attrs['l_slope']}, gate {a.gate})")
    for s in ("train", "val", "test"):
        r = rows(tab, s); print(f"  {s:5}: {len(r)} scoring rows, states {r.state_label.value_counts().sort_index().to_dict()}")
    v = rows(tab, "val")
    print("reference rule (median K) on validation:", scores(v.state_label.to_numpy(), rule_predict(v, tab.attrs["compensation"])))
