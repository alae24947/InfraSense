"""Test of the retraining criterion of the Fog model (Jalon 3 task D8, Maroua). No network. Exit 0 = all PASS.
Usage: python 02_Code_Source/scripts/test_retrain_criterion.py   (needs 04_Donnees/dataset_v3.csv: generate_v3.py)

A small model of the selected kind is published with retrain.py in a temporary MODELS_DIR, then the criterion
(ia/training/retrain_criterion.py) is applied to validation windows (8 sequences of one building):
  no drift -> OK; constant f_hz offset -> CHECK (never RETRAIN: it may be damage); temperatures far outside the
  training range -> C2 reported; MPU error on 1 telemetry in 3 -> MAINTENANCE; too little data -> not enough data.
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np

SRC = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SRC / "ia" / "training"), str(SRC / "ia" / "data_preprocessing"), str(SRC / "fog" / "anomaly_detection")]
import dataset_io as dio          # noqa: E402
import fog_features as ff         # noqa: E402
import fog_model_io as fmio       # noqa: E402
import retrain                    # noqa: E402
import retrain_criterion as rc    # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="infrasense_criterion_"))
res = []


def check(ok, what):
    res.append(bool(ok)); print(f"{'PASS' if ok else 'FAIL'} {what}")


try:
    cfg = json.loads(retrain.CONFIG.read_text(encoding="utf-8"))
    fast = {k: 20 for k in ("n_estimators", "max_iter") if k in cfg["estimator"]["params"]}
    cfg["estimator"]["params"] = {**cfg["estimator"]["params"], **fast}
    (TMP / "cfg.json").write_text(json.dumps(cfg), encoding="utf-8")
    retrain.main(["--models-dir", str(TMP / "m"), "--config", str(TMP / "cfg.json"), "--reason", "D8 test"])
    model, meta = fmio.load(TMP / "m")
    tr = rc.train_t_range(meta)
    val = dio.load("v3").query("split == 'val'")
    wins = [w for _, w in rc.batches(val)][:4]

    def decide(f):
        return [rc.assess(rc.replay(f(w), model, meta), tr)["decision"] for w in wins]

    d = decide(lambda w: w)
    check(d == ["OK"] * len(wins), f"no drift: {d}")
    d = decide(lambda w: w.assign(f_hz=w.f_hz * 0.985))
    check(d == ["CHECK"] * len(wins), f"constant f_hz offset -1.5 %: {d} (inspect, never RETRAIN)")
    r = rc.assess(rc.replay(wins[0].assign(t_c=wins[0].t_c + 15), model, meta), tr)
    check(any(x.startswith("C2") for x in r["reasons"]) and r["decision"] in ("RETRAIN", "CHECK"),
          f"temperatures +15 degC: {r['decision']}, C2 reported")
    d = decide(lambda w: w.assign(flags=np.where(np.arange(len(w)) % 3 == 0, w["flags"] | ff.FLAG_MPU, w["flags"])))
    check(d == ["MAINTENANCE"] * len(wins), f"MPU error on 1 telemetry in 3: {d}")
    r = rc.assess(rc.replay(wins[0].head(30), model, meta), tr)
    check(r["decision"] == "not enough data", f"30 telemetries only: {r['decision']}")
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print(f"\nRETRAIN CRITERION: {sum(res)}/{len(res)} PASS")
sys.exit(0 if all(res) else 1)
