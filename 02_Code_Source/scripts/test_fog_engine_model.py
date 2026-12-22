"""Test of the Fog engine with a trained state model (Jalon 3 task D4). No network. Exit 0 = all PASS.
Usage: python 02_Code_Source/scripts/test_fog_engine_model.py    (needs 04_Donnees/dataset_v3.csv: generate_v3.py)

1. A small model of the selected kind (fog_model_config.json, fewer iterations) is published with retrain.py into a
   temporary MODELS_DIR, then loaded by FogEngine.with_latest_model (the Fog service's start-up path).
2. Same decisions in training and in the Fog: dataset v3 sequences (one per regime, validation and test) replayed as
   JSON telemetry through the engine give, row by row, the SAME state as the model applied to the offline feature
   table of fog_dataset.py (the table used for selection and for the test score).
3. Before K valid windows no decision is published (start-up warm-up, team decision 21 Dec); after, method =
   "model:fog-vN". After a model swap the rule window is already full: the rule decides ("model warm-up") until the
   new model has its own history (point 5).
4. Every fog/state message validates against the contract (no schema change: method is a free string).
5. set_model(None, None) goes back to the rule; set_model(model, meta) restarts the warm-up.
6. Without any published model, with_latest_model falls back to the rule.
"""
import json
import math
import shutil
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SRC / "fog" / "anomaly_detection"), str(SRC / "scripts"), str(SRC / "ia" / "data_preprocessing"),
                str(SRC / "ia" / "training")]
import dataset_io as dio      # noqa: E402
import fog_dataset as fd      # noqa: E402
import fog_engine as fe       # noqa: E402
import fog_model_io as fmio   # noqa: E402
import retrain                # noqa: E402
import validate_contract as vc  # noqa: E402

COMP_FILE = SRC / "fog" / "temperature_compensation" / "compensation_v3.json"
TMP = Path(tempfile.mkdtemp(prefix="infrasense_fogengine_model_"))
res = []


def check(ok, what):
    res.append(bool(ok)); print(f"{'PASS' if ok else 'FAIL'} {what}")


def num(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)


def msg(r):
    return {"schema": 1, "node": "node1", "bldg": r["bldg"], "seq": int(r["seq"]), "ts_ms": int(r["ts_ms"]),
            "fw": "edge-0.2.0", "rms_g": float(r["rms_g"]), "peak_g": float(r["peak_g"]), "crest": float(r["crest"]),
            "f_hz": float(r["f_hz"]), "t_c": num(r["t_c"]), "rh": num(r["rh"]), "crack_mm": num(r["crack_mm"]),
            "flags": int(r["flags"]), "n_win": 4, "overflow": 0}


try:
    # 1. publish a small model of the selected kind, load it like the service does
    cfg = json.loads(retrain.CONFIG.read_text(encoding="utf-8"))
    fast = {k: 20 for k in ("n_estimators", "max_iter") if k in cfg["estimator"]["params"]}
    cfg["estimator"]["params"] = {**cfg["estimator"]["params"], **fast}
    (TMP / "cfg.json").write_text(json.dumps(cfg), encoding="utf-8")
    full = retrain.main(["--models-dir", str(TMP / "models"), "--config", str(TMP / "cfg.json"), "--reason", "D4 test"])
    eng0 = fe.FogEngine.with_latest_model(COMP_FILE, models_dir=TMP / "models")
    check(eng0.model_version == full["model_version"] == "fog-v1", f"with_latest_model loads {eng0.model_version}")
    model, meta = fmio.load(TMP / "models")

    # 2-4. replay sequences through the engine; compare with the offline table
    df = dio.load("v3")
    fb = meta["feature_builder"]
    tab = fd.build("v3", meta["compensation"], k=fb["k"], l_slope=fb["l_slope"], gate=fb["gate"], df=df)
    pick = df[df.split != "train"].groupby(["split", "regime"]).seq_id.first().tolist()
    n_cmp = n_diff = n_warm_ok = n_warm = n_none = 0
    methods, schema_errs = set(), []
    state_msgs = []
    for sid in pick:
        eng = fe.FogEngine.from_file(COMP_FILE, model=model, model_meta=meta)
        rows = df[df.seq_id == sid].sort_values("ts_ms").to_dict("records")
        t = tab[tab.seq_id == sid].reset_index(drop=True)
        for i, r in enumerate(rows):
            out = eng.handle(f"m2i2a/equipe21/{r['bldg']}/telemetry", json.dumps(msg(r)), r["ts_ms"])
            if out is None:
                n_none += int(not bool(t.ready[i]))         # start-up warm-up: nothing published yet
                continue
            state_msgs.append(out)
            schema_errs += vc.validate("fog_state", out)
            methods.add(out["method"].split(":")[0])
            if bool(t.ready[i]):
                n_cmp += 1
                off = int(model.predict([t.loc[i, meta["features"]].to_numpy(dtype=float)])[0])
                n_diff += int(out["state"] != off or out["method"] != f"model:{meta['model_version']}")
            else:
                n_warm += 1
                n_warm_ok += int(out["method"].endswith("(model warm-up)"))
    check(all(o.get("model_version") == meta["model_version"] for o in state_msgs),
          f"every fog/state message carries model_version {meta['model_version']}")
    check(n_cmp > 1000 and n_diff == 0,
          f"engine = offline model on {n_cmp} ready telemetries of {len(pick)} val/test sequences ({n_diff} differences)")
    check(n_none > 0 and n_warm == 0, f"start-up warm-up: no decision on the {n_none} telemetries before K valid windows")
    check(not schema_errs and methods == {"model"},
          f"every fog/state message valid against the contract; methods {sorted(methods)}")

    # 5. switching models
    eng = fe.FogEngine.from_file(COMP_FILE, model=model, model_meta=meta)
    rows = df[df.seq_id == pick[0]].sort_values("ts_ms").to_dict("records")[:40]
    outs = [eng.handle(f"m2i2a/equipe21/{r['bldg']}/telemetry", json.dumps(msg(r)), 0) for r in rows]
    eng.set_model(None, None)
    o_rule = eng.handle(f"m2i2a/equipe21/{rows[0]['bldg']}/telemetry", json.dumps(dict(msg(rows[-1]), seq=10**6)), 0)
    eng.set_model(model, meta)
    o_new = eng.handle(f"m2i2a/equipe21/{rows[0]['bldg']}/telemetry", json.dumps(dict(msg(rows[-1]), seq=10**6 + 1)), 0)
    check(outs[-1]["method"].startswith("model:") and o_rule["method"] == "median_K12"
          and o_new["method"].endswith("(model warm-up)") and eng.stats["model_loads"] == 3,
          "set_model(None) -> rule; set_model(model) -> warm-up again (history restarted)")

    # 6. no model published -> rule
    empty = TMP / "empty"; empty.mkdir()
    check(fe.FogEngine.with_latest_model(COMP_FILE, models_dir=empty).model_version is None,
          "no metadata.json in MODELS_DIR -> the engine keeps the rule")
    # 7. check_model_version: loads on version change, no-op otherwise
    eng2 = fe.FogEngine.from_file(COMP_FILE)          # rule only, model_version None
    check(eng2.model_version is None, "engine without a model has model_version None")
    ok = fe.check_model_version(eng2, TMP / "models")
    check(ok is True and eng2.model_version == full["model_version"],
          f"check_model_version loads the published model (version {full['model_version']})")
    ok2 = fe.check_model_version(eng2, TMP / "models")
    check(ok2 is False, "check_model_version does nothing when the version is unchanged")

finally:
    shutil.rmtree(TMP, ignore_errors=True)

print(f"\nFOG ENGINE + MODEL: {sum(res)}/{len(res)} PASS")
sys.exit(0 if all(res) else 1)
