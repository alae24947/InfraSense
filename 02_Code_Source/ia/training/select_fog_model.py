"""Task D3 (Jalon 3), Maroua's share: choose the Fog structural-state model on VALIDATION (dataset v3).

    python 02_Code_Source/ia/training/select_fog_model.py            # compare, choose, write fog_model_config.json
    python 02_Code_Source/ia/training/select_fog_model.py --no-write # compare and print only

Starts from Alae's preparation (D3): features fog/anomaly_detection/fog_features.py (fogfeat-1, the code the Fog runs),
feature table and splits ia/data_preprocessing/fog_dataset.py, gate "device" = the flags the Fog really receives
(protocol (b) of label_rule.md), rows = ready and not is_fault.

Candidates, fixed before looking at the results:
  - reference : the current Fog rule, median of the last K valid d_hat, thresholds 0.02 / 0.06 (DD-4);
  - advanced  : random forest and gradient boosting (HistGradientBoosting), WITH and WITHOUT crack_mm;
  - history K in {6, 12, 24} telemetries (1 min, 2 min, 4 min at 10.24 s), slope window L = 3 K: this is the
    recalibration of K for one window every 10.24 s (task D4), done here once for the rule and the models.
Selection rule (fixed in advance): highest validation macro-F1 (Normal, Surveillance, Danger) among candidates with
H1 <= 5 % (false alarms on healthy rows, label_rule 4.7); macro-F1 rounded to 0.001; tie -> the simpler candidate
(rule < random forest < gradient boosting; without crack < with crack; smaller K).
Writes ia/training/fog_model_config.json (read by retrain.py, Alae's D8 script) and results_fog_state_v3_val.md.
Test is NOT used here: evaluate_fog_model_test.py, once. Values are [I]: scores on simulated data.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1]
sys.path.insert(0, str(SRC / "ia" / "data_preprocessing"))
sys.path.insert(0, str(SRC / "fog" / "anomaly_detection"))
import dataset_io as dio        # noqa: E402
import fog_dataset as fd        # noqa: E402
import fog_features as ff       # noqa: E402

CONFIG = HERE / "fog_model_config.json"
OUT = HERE / "results_fog_state_v3_val.md"
KS = (6, 12, 24)
H1_MAX = 0.05
SEED = 2027
ESTIMATORS = {
    "random forest": {"class": "sklearn.ensemble.RandomForestClassifier",
                      "params": {"n_estimators": 200, "max_depth": 12, "min_samples_leaf": 5,
                                 "class_weight": "balanced", "random_state": SEED, "n_jobs": -1}},
    "gradient boosting": {"class": "sklearn.ensemble.HistGradientBoostingClassifier",
                          "params": {"max_iter": 300, "learning_rate": 0.05, "max_leaf_nodes": 31,
                                     "class_weight": "balanced", "random_state": SEED}},
}


def make(spec):
    import importlib
    mod, _, cls = spec["class"].rpartition(".")
    return getattr(importlib.import_module(mod), cls)(**spec["params"])


def delay_min(t, p):
    """Median minutes from the first damaged telemetry to the first alarm at or after it (crack sequences);
    and the number of crack sequences never alarmed."""
    t = t.assign(p=p)
    delays, missed = [], 0
    for _, g in t[t.regime == "crack_progression"].groupby("seq_id"):
        dmg = g[g.state_label >= 1]
        if dmg.empty:
            continue
        t0 = dmg.ts_ms.min()
        hit = g[(g.p >= 1) & (g.ts_ms >= t0)]
        if hit.empty:
            missed += 1
        else:
            delays.append((hit.ts_ms.min() - t0) / 60000)
    return (float(np.median(delays)) if delays else float("nan")), missed


def evaluate(tab, split, predict):
    """label_rule 4.7-4.8: per-class F1, macro-F1, H1, delay, subsets benign_crack (H1) and no_crack_gauge (recall)."""
    r = fd.rows(tab, split)
    s = fd.scores(r.state_label.to_numpy(), predict(r))
    d, missed = delay_min(r, predict(r))
    out = {"F1 Normal": s["f1"]["normal"], "F1 Surv.": s["f1"]["surveillance"], "F1 Danger": s["f1"]["danger"],
           "macro-F1": s["f1_macro"], "H1 %": 100 * s["h1"], "delay S (min)": d, "missed seqs": missed}
    for var, key, col in (("benign_crack", "h1", "H1 benign_crack %"),
                          ("no_crack_gauge", "recall_damaged", "recall no_crack_gauge %")):
        sub = fd.subset(tab, split, var)
        v = fd.scores(sub.state_label.to_numpy(), predict(sub))[key] if len(sub) else None
        out[col] = None if v is None else 100 * v
    out["rows"] = s["n"]
    return out


def candidates(tab, k):
    """(name, kind rank, with_crack, spec, predict function on rows) for one K; models fit on train rows."""
    comp = tab.attrs["compensation"]
    yield f"rule: median K={k}", 0, False, None, lambda r: fd.rule_predict(r, comp)
    tr = fd.rows(tab, "train")
    for rank, (name, spec) in enumerate(ESTIMATORS.items(), start=1):
        for with_crack in (False, True):
            names = ff.feature_names(with_crack)
            m = make(spec).fit(tr[names].to_numpy(dtype=float), tr.state_label.to_numpy())
            yield (f"{name}, {'with' if with_crack else 'without'} crack_mm, K={k}", rank, with_crack, spec,
                   lambda r, m=m, names=names: m.predict(r[names].to_numpy(dtype=float)))


def fmt(v, col):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return ""
    if col.startswith(("F1", "macro")):
        return f"{v:.3f}"
    return f"{v:.1f}" if isinstance(v, float) else str(v)


def table(res, best):
    cols = list(next(iter(res.values()))["m"])
    lines = ["| Candidate | " + " | ".join(cols) + " |", "|---|" + "---|" * len(cols)]
    for name, r in res.items():
        label = f"**{name} (selected)**" if name == best else name
        lines.append(f"| {label} | " + " | ".join(fmt(r["m"][c], c) for c in cols) + " |")
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()
    df = dio.add_flags(dio.load("v3"))
    comp = fd.fit_compensation(df)                       # train rows only
    res = {}
    for k in KS:
        tab = fd.build("v3", comp, k=k, l_slope=3 * k, gate="device", df=df)
        for name, rank, with_crack, spec, pred in candidates(tab, k):
            res[name] = {"m": evaluate(tab, "val", pred), "rank": rank, "with_crack": with_crack, "spec": spec, "k": k}
            m = res[name]["m"]
            print(f"{name:45s} macro-F1 {m['macro-F1']:.3f}  H1 {m['H1 %']:.1f} %")
    ok = [n for n, r in res.items() if r["m"]["H1 %"] <= 100 * H1_MAX]
    best = max(ok, key=lambda n: (round(res[n]["m"]["macro-F1"], 3), -res[n]["rank"], -res[n]["with_crack"], -res[n]["k"]))
    b = res[best]
    print(f"\nselected on validation: {best}")

    rule12 = res["rule: median K=12"]["m"]["macro-F1"]
    lines = ["# Fog structural-state model on dataset v3, validation split (task D3, Maroua's share)", "",
             "Generated by `02_Code_Source/ia/training/select_fog_model.py`. Features `fog_features.py` "
             f"({ff.FEATURES_VERSION}, Alae), feature table `fog_dataset.py`, gate **device** (the flags the Fog really "
             "receives, protocol (b)), rows = ready and not faulty. Fit on train, compared on validation; **test not "
             "used** (`evaluate_fog_model_test.py`, once). Values are [I]: scores on simulated data.", "",
             "Selection rule (fixed in advance): best validation macro-F1 with H1 ≤ 5 %; tie (0.001) → simpler "
             "candidate (rule, then random forest, then gradient boosting; without crack_mm; smaller K). "
             "K = history in telemetries (10.24 s each), slope window L = 3 K.", "",
             "## Validation", ""] + table(res, best) + [
             "", f"**Selected on validation:** `{best}`: macro-F1 {b['m']['macro-F1']:.3f} vs "
             f"{rule12:.3f} for the current rule (median K = 12), H1 {b['m']['H1 %']:.1f} %.", "",
             "Columns: per-class F1 and macro-F1 over Normal / Surveillance / Danger; H1 = healthy telemetries with an "
             "alarm; delay S = median minutes from the first damaged telemetry to the first alarm (crack sequences); "
             "H1 benign_crack = false alarms where the crack opens without damage (label_rule 4.8: must stay low); "
             "recall no_crack_gauge = damaged telemetries detected when the gauge shows nothing (must stay high).", "",
             "## K for one telemetry every 10.24 s (task D4)", "",
             f"K = {b['k']} telemetries ({b['k'] * 10.24 / 60:.1f} min of history), slope window L = {3 * b['k']}. "
             "Chosen with the model above (same rule, same validation rows). The Fog engine uses the K of "
             "`fog_model_config.json` / the model metadata.", ""]
    if b["spec"] is None:
        lines += ["The rule was selected: no model is published; `fog_model_config.json` keeps its estimator.", ""]
    if a.no_write:
        print("\n".join(lines)); return
    OUT.write_text("\n".join(lines), encoding="utf-8")
    if b["spec"] is not None:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        cfg.update({"status": f"Selected by Maroua on validation (D3, {OUT.name}): {best}. retrain.py only reads this file.",
                    "estimator": b["spec"], "with_crack": b["with_crack"], "k": b["k"], "l_slope": 3 * b["k"],
                    "gate": "device"})
        CONFIG.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {CONFIG.relative_to(dio.ROOT)}")
    print(f"wrote {OUT.relative_to(dio.ROOT)}")


if __name__ == "__main__":
    main()
