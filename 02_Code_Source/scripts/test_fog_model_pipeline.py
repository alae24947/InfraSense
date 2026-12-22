"""Tests of the Fog model pipeline (Jalon 3 D3 preparation + D8 retraining). No network. Exit 0 = all PASS.
Usage: python 02_Code_Source/scripts/test_fog_model_pipeline.py      (needs 04_Donnees/dataset_v3.csv: generate_v3.py)

1. Same function in training and in the Fog: dataset v3 rows replayed as JSON telemetry through fog_engine.FogEngine
   (the live Fog) give the same median and state as fog_features.HistoryFeatures (used by fog_dataset.py).
2. The validity gate of fog_features equals fog_engine's for every flag value.
3. Slope and MAD on known inputs; causality (a feature never depends on a later row).
4. fog_dataset: splits from the dataset column, scoring rows = ready and not faulty, no duplicate column, subsets.
5. Model format: save -> load round trip, versions N+1, metadata.json = latest, schema rejects bad metadata,
   sha256 and feature-version mismatches refused.
6. retrain.py: publishes fog_v1 then fog_v2, refuses a validation drop, writes nothing in --dry-run.
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SRC / "fog" / "anomaly_detection"), str(SRC / "scripts"), str(SRC / "ia" / "data_preprocessing"),
                str(SRC / "ia" / "training")]
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import dataset_io as dio  # noqa: E402
import fog_dataset as fd  # noqa: E402
import fog_engine as fe  # noqa: E402
import fog_features as ff  # noqa: E402
import fog_model_io as fmio  # noqa: E402
import retrain  # noqa: E402

COMP_FILE = SRC / "fog" / "temperature_compensation" / "compensation_v3.json"
COMP = json.loads(COMP_FILE.read_text(encoding="utf-8"))
TMP = Path(tempfile.mkdtemp(prefix="infrasense_fogmodel_"))
res = []


def check(ok, what):
    res.append(bool(ok)); print(f"{'PASS' if ok else 'FAIL'} {what}")


def msg(r):
    return {"schema": 1, "node": "node1", "bldg": r["bldg"], "seq": int(r["seq"]), "ts_ms": int(r["ts_ms"]), "fw": "edge-0.1.0",
            "rms_g": float(r["rms_g"]), "peak_g": float(r["peak_g"]), "crest": float(r["crest"]), "f_hz": float(r["f_hz"]),
            "t_c": float(r["t_c"]), "rh": float(r["rh"]), "crack_mm": float(r["crack_mm"]), "flags": int(r["flags"]), "n_win": 4, "overflow": 0}


df = dio.load("v3")

# 1. live Fog vs shared features, on one sequence of each regime per split (val + test)
pick = df[df.split != "train"].groupby(["split", "regime"]).seq_id.first().tolist()
n_cmp = n_bad = n_warm = 0
for sid in pick:
    rows = df[df.seq_id == sid].sort_values("ts_ms").to_dict("records")
    eng = fe.FogEngine(COMP, k=ff.DEFAULT_K)
    hf = ff.HistoryFeatures(COMP)
    for r in rows:
        m = msg(r)
        out = eng.handle(f"m2i2a/equipe21/{r['bldg']}/telemetry", json.dumps(m), 0)
        f = hf.update(m)
        if out is None and f is None:
            continue
        if out is None and f is not None and f["n_valid"] < eng.k:   # start-up warm-up (21 Dec): Fog silent, by design
            n_warm += 1
            continue
        n_cmp += 1
        if out is None or f is None or abs(out["resid_rel"] - round(f["d_med"], 5)) > 1e-9 \
                or out["state"] != ff.rule_state(f["d_med"], ff.Compensation(COMP)) or out["n_valid"] != f["n_valid"]:
            n_bad += 1
check(n_cmp > 1000 and n_bad == 0 and n_warm > 0, f"fog_engine (live Fog) and fog_features agree on median, state and n_valid ({n_cmp} telemetries, {len(pick)} sequences, {n_bad} differences; {n_warm} start-up telemetries with fewer than K valid windows: no decision, by design)")

# 2. gate parity on every flag byte
base = {"f_hz": 6.8, "t_c": 20.0}
same = all(ff.frequency_valid({**base, "flags": fl}) == (not (fl & fe.INVALID_MASK)) for fl in range(256))
check(same and ff.INVALID_MASK == fe.INVALID_MASK, "validity gate identical to fog_engine for all 256 flag values")

# 3. slope, MAD, causality
pts = [(i * 10240, 0.01 + 0.002 * i) for i in range(36)]
s = ff.slope_per_hour(pts)
check(abs(s - 0.002 * 3_600_000 / 10240) < 1e-9, f"slope of a known line: {s:.4f} per hour")
hf = ff.HistoryFeatures(COMP, k=3, l_slope=5)
outs = [hf.update({"bldg": "building1", "ts_ms": i * 10240, "t_c": 20.0, "crack_mm": 0.3, "flags": 0,
                   "f_hz": ff.Compensation(COMP).f_exp("building1", 20.0) * (1 - d)}) for i, d in enumerate((0.0, 0.03, 0.01, 0.10))]
check(abs(outs[2]["d_med"] - 0.01) < 1e-9 and abs(outs[3]["d_med"] - 0.03) < 1e-9 and abs(outs[2]["d_mad"] - 0.01) < 1e-9
      and outs[1]["ready"] is False and outs[2]["ready"] is True, "median / MAD over the last K, ready after K valid windows")
seq = df[df.seq_id == pick[0]]
full = fd.build("v3", COMP, df=df[df.seq_id.isin(pick)])
cut = fd.build("v3", COMP, df=df[df.seq_id.isin(pick) & ((df.seq_id != pick[0]) | (df.ts_ms <= seq.ts_ms.iloc[60]))])
a = full[full.seq_id == pick[0]].iloc[:61][ff.FEATURE_NAMES].to_numpy()
b = cut[cut.seq_id == pick[0]][ff.FEATURE_NAMES].to_numpy()
check(np.allclose(a, b, equal_nan=True), "causal: removing the future rows of a sequence leaves the past features unchanged")

# 4. fog_dataset
tab = fd.build("v3", COMP)
check(not tab.columns.duplicated().any() and list(tab.columns) == fd.KEY_COLUMNS + fd.FEATURES, "feature table: key columns + 7 features, no duplicate")
check(set(tab.split) == {"train", "val", "test"} and (tab.groupby("seq_id").split.nunique() == 1).all(), "splits = dataset column, one split per sequence")
r = fd.rows(tab, "val")
check(r.ready.all() and not r.is_fault.any() and r[fd.FEATURES].notna().all().all(), f"scoring rows: ready, no fault, no missing feature ({len(r)} val rows)")
check(len(fd.subset(tab, "val", "benign_crack")) > 0 and (fd.subset(tab, "val", "benign_crack").state_label == 0).all()
      and (fd.subset(tab, "val", "no_crack_gauge").state_label > 0).any(), "label_rule 4.8 subsets available on validation")
X, y = fd.xy(r, with_crack=False)
check(X.shape[1] == 5 and set(np.unique(y)) == {0, 1, 2}, "ablation without crack_mm drops the 2 crack features")

# 5. model format
from sklearn.tree import DecisionTreeClassifier  # noqa: E402
Xt, yt = fd.xy(fd.rows(tab, "train"))
est = DecisionTreeClassifier(max_depth=3, random_state=0).fit(Xt, yt)
D = TMP / "models"
meta = {"features": ff.FEATURE_NAMES,
        "feature_builder": {"module": "fog/anomaly_detection/fog_features.py", "version": ff.FEATURES_VERSION, "k": 12, "l_slope": 36, "gate": "device"},
        "compensation": COMP, "estimator": {"class": "sklearn.tree.DecisionTreeClassifier", "params": {"max_depth": 3}},
        "training_data": {"dataset": "dataset_v3.csv", "md5": "x", "rows_fit": len(yt), "split_fit": "train", "ts_first_ms": 0, "ts_last_ms": 1},
        "metrics": {"val": {"f1_macro": 0.5, "f1": {}, "h1": 0.1}}, "reason": "test"}
m1 = fmio.save(est, meta, D); m2 = fmio.save(est, meta, D)
latest = json.loads((D / "metadata.json").read_text(encoding="utf-8"))
check(m1["model_version"] == "fog-v1" and m2["model_version"] == "fog-v2" and m2["previous"] == "fog-v1" and latest == m2
      and fmio.versions(D) == [1, 2], "versions fog-v1, fog-v2; metadata.json = latest; previous recorded")
e2, mm = fmio.load(D)
check(mm["model_version"] == "fog-v2" and (e2.predict(Xt[:50]) == est.predict(Xt[:50])).all(), "load() returns the same model")
try:
    fmio.save(est, {**meta, "features": ["nope"]}, D); ok = False
except ValueError:
    ok = fmio.versions(D) == [1, 2]
check(ok, "metadata against the contract schema: an unknown feature is refused, nothing written")
p = D / "fog_v2.joblib"; raw = p.read_bytes(); p.write_bytes(raw + b"x")
try: fmio.load(D); ok = False
except ValueError: ok = True
p.write_bytes(raw)
bad = dict(latest); bad["feature_builder"] = {**latest["feature_builder"], "version": "fogfeat-0"}
(D / "metadata.json").write_text(json.dumps(bad), encoding="utf-8")
try: fmio.load(D); ok2 = False
except ValueError: ok2 = True
(D / "metadata.json").write_text(json.dumps(latest), encoding="utf-8")
check(ok and ok2, "load() refuses a modified .joblib (sha256) and another feature version")
check(fmio.predict_state(e2, mm, None) is None and fmio.predict_state(e2, mm, {**dict.fromkeys(ff.FEATURE_NAMES, 0.0), "ready": False}) is None,
      "no decision before K valid windows")

# 6. retrain.py
R = TMP / "retrain"
cfg = json.loads(retrain.CONFIG.read_text(encoding="utf-8"))
fast = {k: 20 for k in ("n_estimators", "max_iter") if k in cfg["estimator"]["params"]}   # small model, any estimator (D3: HGB)
cfg["estimator"]["params"] = {**cfg["estimator"]["params"], **fast}
(TMP / "cfg.json").write_text(json.dumps(cfg), encoding="utf-8")
args = ["--models-dir", str(R), "--config", str(TMP / "cfg.json")]
retrain.main(args + ["--dry-run"])
check(not R.exists() or not any(R.iterdir()), "--dry-run writes nothing")
f1 = retrain.main(args + ["--reason", "test v1"]); f2 = retrain.main(args + ["--reason", "test v2"])
check(f1["model_version"] == "fog-v1" and f2["previous"] == "fog-v1" and f2["metrics"]["val"]["f1_macro"] == f1["metrics"]["val"]["f1_macro"]
      and "test" not in json.dumps(f2["metrics"]).replace('"test v', ""), "retrain.py: fog-v1 then fog-v2, same validation F1 (deterministic), no test metrics")
hi = json.loads((R / "metadata.json").read_text(encoding="utf-8")); hi["metrics"]["val"]["f1_macro"] = 0.999
(R / "metadata.json").write_text(json.dumps(hi), encoding="utf-8")
try:
    retrain.main(args + ["--reason", "should be refused"]); refused = False
except SystemExit as e:
    refused = "REFUSED" in str(e) and fmio.versions(R) == [1, 2]
check(refused, "retrain.py refuses a validation macro-F1 drop > max_val_f1_drop and writes nothing")

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{sum(res)}/{len(res)} PASS")
sys.exit(0 if all(res) else 1)
