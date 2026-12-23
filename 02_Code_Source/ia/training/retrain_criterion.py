"""Task D8 (Jalon 3), the modelling role's share: the RETRAINING CRITERION of the Fog state model (supervision, CdC 4.3).
The data role's share is retrain.py (how to retrain and version); this file decides WHEN, from the unlabelled telemetry the
Cloud receives.

    python 02_Code_Source/ia/training/retrain_criterion.py --csv received.csv        # decision per building
    python 02_Code_Source/ia/training/retrain_criterion.py --study                   # thresholds on validation + drift
                                                                                      # scenarios -> results file
Input CSV: telemetry rows (contract fields bldg, ts_ms, t_c, crack_mm, f_hz, flags; the v3 dataset columns work)
of one monitoring window, for example the last 24 h stored by the Cloud. Model: the latest of MODELS_DIR
(fog_model_io.load), whose metadata gives the features, the compensation and the training data.

The Cloud data has no labels, so the criterion watches what can drift without labels. Per building:
  C1 drift of the compensated frequency. The model calls healthy the telemetries it predicts Normal; on them the
     compensated residual d_hat should stay near 0 and not depend on temperature. Fit d_hat = c + s (T - T_med)
     on those telemetries over the window:
       C1a E_temp = |s| x (largest |T - T_med|) = what the temperature alone adds to d_hat at the extremes of the
           window -> RETRAIN: the compensation is wrong (season, P23 slope sign); retraining refits it.
       C1b E_offset = |c| = a constant shift of the healthy baseline -> CHECK, never an automatic retraining: it
           can be a sensor recalibration, but also a slow loss of stiffness below the Surveillance threshold, and
           retraining on it would teach the model that the damage is healthy. Inspect first.
     Threshold 0.010 for both = half the Surveillance threshold (0.02): beyond it, temperature or baseline alone
     moves a healthy building halfway to an alarm. Checked on validation (results file): normal data stays far
     below (no false decision); the drift scenarios cross it.
  C2 temperature outside the training range -> RETRAIN. Share of valid telemetries with t_c outside
     [train min - 0.5, train max + 0.5] degC (0.5 degC = DHT22 accuracy, as the dataset tests) above 10 %: the model
     would extrapolate on a large part of the day (10 % of 24 h = 2.4 h); new data covering that range is needed.
  C3 data quality -> MAINTENANCE, no retraining. Median valid_frac (share of usable frequency windows, fog_features)
     below 0.8: the sensor or the network is the problem, retraining on such data would hide it.
No decision on fewer than 200 telemetries (about 34 min); C1 also needs 200 predicted-Normal telemetries over a
temperature spread >= 2 degC; otherwise "not enough data". A RETRAIN decision prints the retrain.py command; retraining itself needs
labelled rows (retrain.py --extra-csv), which a RETRAIN decision asks the team to produce (new scenario or labels).
Model quality on labelled data stays checked by retrain.py (refuses a validation macro-F1 drop > 0.02).
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1]
sys.path[:0] = [str(SRC / "ia" / "data_preprocessing"), str(SRC / "fog" / "anomaly_detection")]
import dataset_io as dio      # noqa: E402
import fog_features as ff     # noqa: E402
import fog_model_io as fmio   # noqa: E402

E_MAX = 0.010                 # C1: half of d_surveillance (0.02)
T_OUT_MAX = 0.10              # C2: share of valid telemetries outside the training temperature range
T_TOL = 0.5                   # C2: DHT22 accuracy (degC)
VALID_FRAC_MIN = 0.8          # C3
MIN_NORMAL, MIN_T_SPREAD = 200, 2.0
GAP_RESET_MS = 10 * 60 * 1000  # history restarts after a 10 min gap (the Fog would have no recent window either)
OUT = HERE / "results_retrain_criterion_v3.md"


def replay(df, model, meta):
    """Features (the Fog's own code) and model predictions for every telemetry of df, per building, in time order."""
    fb = meta["feature_builder"]
    hf = ff.HistoryFeatures(meta["compensation"], k=fb["k"], l_slope=fb["l_slope"])
    rows = []
    for b, g in df.sort_values("ts_ms").groupby("bldg", sort=False):
        last = None
        for r in g.to_dict("records"):
            if last is not None and r["ts_ms"] - last > GAP_RESET_MS:
                hf.reset(b)
            last = r["ts_ms"]
            m = {k: (None if pd.isna(r[k]) else r[k]) for k in ("bldg", "ts_ms", "t_c", "crack_mm", "f_hz", "flags")}
            f = hf.update(m)
            if f is None or not f["ready"]:
                continue
            valid = ff.frequency_valid(m)
            rows.append({"bldg": b, "ts_ms": r["ts_ms"], "t_c": m["t_c"], "valid": valid,
                         "d_med": f["d_med"], "valid_frac": f["valid_frac"],
                         "x": ff.HistoryFeatures.vector(f, meta["features"])})
    out = pd.DataFrame(rows)
    if len(out):                                       # one predict call for the whole window (same result, faster)
        out["pred"] = model.predict(np.array(out.pop("x").tolist())).astype(int)
    return out


def assess(r, t_range):
    """Criteria C1-C3 on one building's replayed window (output of replay). Returns a dict with the decision."""
    out = {"n": len(r), "decision": "OK", "reasons": []}
    if len(r) < MIN_NORMAL:                            # no decision on a few minutes of data
        out["decision"] = "not enough data"; out["reasons"].append(f"fewer than {MIN_NORMAL} telemetries"); return out
    out["valid_frac_med"] = float(r.valid_frac.median())
    v = r[r.valid & r.t_c.notna()]
    out["t_out_share"] = float(((v.t_c < t_range[0] - T_TOL) | (v.t_c > t_range[1] + T_TOL)).mean()) if len(v) else 0.0
    nrm = v[v.pred == 0]
    out["n_normal"] = len(nrm)
    if len(nrm) >= MIN_NORMAL and nrm.t_c.max() - nrm.t_c.min() >= MIN_T_SPREAD:
        tm = nrm.t_c.median()
        s, c = np.polyfit(nrm.t_c - tm, nrm.d_med, 1)
        out["E_temp"] = float(abs(s) * max(tm - nrm.t_c.min(), nrm.t_c.max() - tm))
        out["E_offset"] = float(abs(c))
        out["slope_pct_per_C"] = float(100 * s)
    else:
        out["E_temp"] = out["E_offset"] = None
    if out["valid_frac_med"] < VALID_FRAC_MIN:
        out["decision"] = "MAINTENANCE"; out["reasons"].append(f"C3 valid_frac {out['valid_frac_med']:.2f} < {VALID_FRAC_MIN}")
        return out
    if out["E_temp"] is not None and out["E_temp"] > E_MAX:
        out["reasons"].append(f"C1a temperature-dependent drift E_temp {out['E_temp']:.4f} > {E_MAX}")
    if out["t_out_share"] > T_OUT_MAX:
        out["reasons"].append(f"C2 {100 * out['t_out_share']:.0f} % of telemetries outside the training temperatures")
    if out["reasons"]:
        out["decision"] = "RETRAIN"
    if out["E_offset"] is not None and out["E_offset"] > E_MAX:
        out["reasons"].append(f"C1b baseline offset E_offset {out['E_offset']:.4f} > {E_MAX}: inspect before any retraining")
        out["decision"] = "CHECK"                       # CHECK wins over RETRAIN: never retrain on possible damage
    if not out["reasons"] and out["E_temp"] is None:
        out["decision"] = "not enough data"; out["reasons"].append("C1 needs >= 200 Normal telemetries over >= 2 degC")
    return out


def train_t_range(meta):
    """Temperature range of the rows the model was fitted on (its training dataset, train split)."""
    name = meta["training_data"]["dataset"].removeprefix("dataset_").removesuffix(".csv")
    t = dio.load(name).query("split == 'train'").t_c
    return float(t.min()), float(t.max())


def batches(df, n_seq=8):
    """Monitoring windows for the study: per building, groups of n_seq consecutive sequences (several hours of data
    spread over days, like a day of Cloud data), half-overlapping."""
    for b, g in df.groupby("bldg"):
        seqs = g.sort_values("ts_ms").seq_id.unique()
        for i in range(0, len(seqs) - n_seq + 1, n_seq // 2):
            yield b, g[g.seq_id.isin(seqs[i:i + n_seq])]


def study(model, meta):
    tr = train_t_range(meta)
    val = dio.load("v3").query("split == 'val'")
    scen = {
        "v3 validation (no drift)": val,
        "v3 validation, f_hz +1.5 % (sensor recalibration)": val.assign(f_hz=val.f_hz * 1.015),
        "v3 validation, f_hz -1.5 % (slow loss of stiffness below Surveillance?)": val.assign(f_hz=val.f_hz * 0.985),
        "dataset_v3_alpha_pos validation (temperature slope > 0, P23)": dio.load("v3_alpha_pos").query("split == 'val'"),
        "v3 validation, temperature +12 degC (season outside training)": val.assign(t_c=val.t_c + 12),
        "v3 validation, MPU error flag on 1 telemetry in 3 (sensor fault)":
            val.assign(flags=np.where(np.arange(len(val)) % 3 == 0, val["flags"] | ff.FLAG_MPU, val["flags"])),
    }
    lines = ["# Retraining criterion of the Fog model on dataset v3 (task D8, share)", "",
             "Generated by `02_Code_Source/ia/training/retrain_criterion.py --study` with model "
             f"`{meta['model_version']}` ({meta['estimator']['class'].rsplit('.', 1)[1]}). Monitoring window = 8 "
             "consecutive sequences of one building (half-overlapping). Values are [I] (simulated data). "
             "Thresholds: C1a E_temp > 0.010 → RETRAIN, C1b E_offset > 0.010 → CHECK (half the Surveillance threshold), C2 > 10 % of telemetries outside "
             f"[{tr[0]:.1f}, {tr[1]:.1f}] ± 0.5 °C (training temperatures), C3 median valid_frac < 0.8 (maintenance, "
             "no retraining). Test split not used.", "",
             "| Scenario | Windows | OK | RETRAIN | CHECK | MAINTENANCE | not enough data | E_temp max | E_offset max |",
             "|---|---|---|---|---|---|---|---|---|"]
    for name, d in scen.items():
        res = [assess(replay(w, model, meta), tr) for _, w in batches(d)]
        et = [x["E_temp"] for x in res if x.get("E_temp") is not None]
        eo = [x["E_offset"] for x in res if x.get("E_offset") is not None]
        cnt = pd.Series([x["decision"] for x in res]).value_counts()
        lines.append(f"| {name} | {len(res)} | " + " | ".join(str(int(cnt.get(k, 0))) for k in
                     ("OK", "RETRAIN", "CHECK", "MAINTENANCE", "not enough data"))
                     + (f" | {max(et):.4f} | {max(eo):.4f} |" if et else " | | |"))
        print(lines[-1])
    lines += ["", "Reading: on validation without drift the criterion asks for nothing (no false retraining on these "
              "windows). Each scenario goes to the criterion meant for it: a constant frequency offset gives CHECK "
              "(inspect: it may be damage below the Surveillance threshold, never retrained automatically); a season "
              "outside the training temperatures is flagged by C2 (RETRAIN), and mostly reported as CHECK because the "
              "extrapolated compensation also shifts the baseline (C1b wins: inspect first); a sensor fault gives MAINTENANCE (C3). The "
              "positive temperature slope (P23) is caught only on the windows with enough temperature spread: the "
              "error grows with the spread, so a full day of Cloud data catches it more often than these windows.", ""]
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {OUT.relative_to(dio.ROOT)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--csv", help="telemetry rows of one monitoring window (contract fields)")
    g.add_argument("--study", action="store_true")
    ap.add_argument("--models-dir", default=str(fmio.MODELS_DIR))
    a = ap.parse_args()
    model, meta = fmio.load(a.models_dir)
    if a.study:
        return study(model, meta)
    df = pd.read_csv(a.csv)
    tr = train_t_range(meta)
    any_retrain = False
    for b, g in df.groupby("bldg"):
        r = assess(replay(g, model, meta), tr)
        any_retrain |= r["decision"] == "RETRAIN"
        e = "" if r.get("E_temp") is None else f", E_temp {r['E_temp']:.4f}, E_offset {r['E_offset']:.4f}"
        print(f"{b}: {r['decision']} ({r['n']} telemetries{e}) {'; '.join(r['reasons'])}")
    if any_retrain:
        print('next: label new data (new scenario or labels), then python 02_Code_Source/ia/training/retrain.py '
              '--extra-csv <labelled.csv> --reason "D8: <criterion>"')
    return 0


if __name__ == "__main__":
    sys.exit(main())
