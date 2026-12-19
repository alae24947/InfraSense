"""Re-train and version the Fog structural-state model (Jalon 3 task D8, Alae's part).

    python 02_Code_Source/ia/training/retrain.py --reason "first model"                      # -> fog_v1
    python 02_Code_Source/ia/training/retrain.py --extra-csv new.csv --reason "D8: drift ..."  # -> fog_v(N+1)
    python 02_Code_Source/ia/training/retrain.py --dry-run                                    # trains, prints, writes nothing

What it does, always the same way:
  1. Loads dataset v3 through dataset_io (validated against its schema) plus optional --extra-csv files: LABELLED rows
     in the v3 columns (for example a newly generated scenario), appended to the TRAIN split only, so validation
     stays fixed and versions remain comparable. Unlabelled Cloud data cannot be used to fit a supervised model.
  2. Fits the temperature compensation on train, builds the features with fog/anomaly_detection/fog_features.py
     (the code the Fog runs), fits the estimator of fog_model_config.json (chosen by Maroua on validation, D3).
  3. Scores on VALIDATION only: macro-F1, F1 per class, H1, the reference rule on the same rows, and the
     label_rule.md 4.8 subsets (benign_crack H1, no_crack_gauge recall). Test is never touched here.
  4. Refuses to publish if validation macro-F1 drops by more than max_val_f1_drop versus the current model
     (same dataset only), unless --force.
  5. Writes models/fog_vN.joblib + fog_vN.json + metadata.json (fog_model_io.py, contract fog_model_metadata.schema.json)
     in --models-dir, the folder served by GET /api/modele/latest.
The retraining CRITERION (when to call this script) is Maroua's part of D8.
"""
import argparse
import hashlib
import importlib
import json
import sys
from pathlib import Path
import pandas as pd

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1]
sys.path.insert(0, str(SRC / "ia" / "data_preprocessing")); sys.path.insert(0, str(SRC / "fog" / "anomaly_detection"))
import dataset_io as dio      # noqa: E402
import fog_dataset as fd      # noqa: E402
import fog_features as ff     # noqa: E402
import fog_model_io as fmio   # noqa: E402

CONFIG = HERE / "fog_model_config.json"


def make_estimator(spec):
    mod, _, cls = spec["class"].rpartition(".")
    if not mod.startswith("sklearn."):
        raise ValueError(f"estimator class must come from scikit-learn, got {spec['class']}")
    return getattr(importlib.import_module(mod), cls)(**spec["params"])


def md5(path):
    return hashlib.md5(Path(path).read_bytes()).hexdigest()


def load_data(version, extra):
    df = dio.load(version)
    info = []
    for p in extra:
        e = dio.load(version, path=p)                                   # same schema checks as the dataset
        e = e.assign(seq_id=e.seq_id + int(df.seq_id.max()), split="train")
        df = pd.concat([df, e], ignore_index=True)
        info.append({"file": Path(p).name, "md5": md5(p), "rows": int(len(e))})
    return df, info


def evaluate(model, tab, names, comp):
    v = fd.rows(tab, "val")
    X, y = v[names].to_numpy(dtype=float), v.state_label.to_numpy()
    out = {"val": fd.scores(y, model.predict(X)), "val_rule": fd.scores(y, fd.rule_predict(v, comp)), "val_subsets": {}}
    for var in ("benign_crack", "no_crack_gauge"):
        s = fd.subset(tab, "val", var)
        if len(s):
            out["val_subsets"][var] = fd.scores(s.state_label.to_numpy(), model.predict(s[names].to_numpy(dtype=float)))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--version", default="v3")
    ap.add_argument("--extra-csv", action="append", default=[], help="labelled rows in the v3 columns, added to train")
    ap.add_argument("--config", default=str(CONFIG))
    ap.add_argument("--models-dir", default=str(fmio.MODELS_DIR))
    ap.add_argument("--reason", default=None, help="why this version is trained (stored in the metadata)")
    ap.add_argument("--force", action="store_true", help="publish even if validation F1 dropped")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if not a.dry_run and not a.reason:
        ap.error("--reason is required to publish a version")
    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    names = ff.feature_names(cfg.get("with_crack", True))

    df, extra = load_data(a.version, a.extra_csv)
    comp = fd.fit_compensation(dio.add_flags(df))
    tab = fd.build(a.version, comp, k=cfg["k"], l_slope=cfg["l_slope"], gate=cfg["gate"], df=df)
    tr = fd.rows(tab, "train")
    model = make_estimator(cfg["estimator"]).fit(tr[names].to_numpy(dtype=float), tr.state_label.to_numpy())
    metrics = evaluate(model, tab, names, comp)
    print(f"features {names} ({ff.FEATURES_VERSION}, K={cfg['k']}, L={cfg['l_slope']}, gate {cfg['gate']}); fit rows {len(tr)}")
    print(f"validation  model: macro-F1 {metrics['val']['f1_macro']}  F1 {metrics['val']['f1']}  H1 {metrics['val']['h1']}")
    print(f"validation  rule : macro-F1 {metrics['val_rule']['f1_macro']}  F1 {metrics['val_rule']['f1']}  H1 {metrics['val_rule']['h1']}")
    for k, s in metrics["val_subsets"].items():
        print(f"validation  {k}: H1 {s['h1']}  recall of damaged rows {s['recall_damaged']}  (n {s['n']})")

    csv = dio._paths(a.version)[0]
    data_md5 = md5(csv)
    prev = fmio.latest_metadata(a.models_dir)
    if prev and prev["training_data"]["md5"] == data_md5:
        drop = prev["metrics"]["val"]["f1_macro"] - metrics["val"]["f1_macro"]
        print(f"current model {prev['model_version']}: validation macro-F1 {prev['metrics']['val']['f1_macro']} (change {-drop:+.4f})")
        if drop > cfg["max_val_f1_drop"] and not a.force:
            sys.exit(f"REFUSED: validation macro-F1 drops by {drop:.4f} > {cfg['max_val_f1_drop']}; nothing written (--force to override)")
    if a.dry_run:
        print("dry run: nothing written"); return None
    meta = {"features": names,
            "feature_builder": {"module": "fog/anomaly_detection/fog_features.py", "version": ff.FEATURES_VERSION,
                                "k": cfg["k"], "l_slope": cfg["l_slope"], "gate": cfg["gate"]},
            "compensation": comp,
            "estimator": {"class": cfg["estimator"]["class"], "params": cfg["estimator"]["params"]},
            "training_data": {"dataset": csv.name, "md5": data_md5, "extra": extra, "rows_fit": int(len(tr)),
                              "split_fit": "train", "ts_first_ms": int(tr.ts_ms.min()), "ts_last_ms": int(tr.ts_ms.max())},
            "metrics": metrics, "reason": a.reason}
    full = fmio.save(model, meta, a.models_dir)
    print(f"written {Path(a.models_dir) / full['file']} ({full['size_bytes'] / 1024:.0f} KB) + {full['model_version'].replace('-', '_')}.json + metadata.json "
          f"[{full['model_version']}, previous {full['previous']}]")
    return full


if __name__ == "__main__":
    main()
