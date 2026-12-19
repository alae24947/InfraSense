"""B2 (Jalon 3): the ONE evaluation of the Edge shock models on the TEST split -> results_edge_v2_test.md.

    python 02_Code_Source/ia/training/evaluate_edge_test.py --dry-run   # same pipeline on VALIDATION, writes nothing
    python 02_Code_Source/ia/training/evaluate_edge_test.py             # the final test evaluation (once)

Protocol (label_rule.md section 4): every choice was made on validation BEFORE this script runs (deployed model =
compressed random forest, 8 trees, depth 6: results_edge_v2_val.md). Test is used once: the script refuses to
run again if results_edge_v2_test.md exists (no re-tuning after seeing test). --force exists only to regenerate
the SAME numbers (e.g. after a crash); it must never be followed by a change of model or threshold.

Reported on test: the current firmware rule, the baseline (logistic regression), the deployed compressed forest,
the 100-tree reference (compression loss on test, for information only), the exported C model (compiled on this
PC, must give the same predictions as Python), and the 60 rows of edge/test_data.h (what the ESP32 replay, task
D2, should reproduce). Values are [M] on synthetic data.
"""
import argparse
import datetime as dt
import hashlib
import re
import sys
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1]
sys.path.insert(0, str(SRC / "ia" / "data_preprocessing"))
sys.path.insert(0, str(SRC / "ia" / "quantization"))
import dataset_io as dio               # noqa: E402
import params_loader                   # noqa: E402
import export_edge_model as exp        # noqa: E402  c_predict(): compiles edge/model_edge.h on this PC

FEATURES = params_loader.FEATURE_ORDER
SHOCK_G_DEFAULT = 0.050                # edge/config.h, the current firmware rule
MODELS = HERE / "models"
OUT = HERE / "results_edge_v2_test.md"
TEST_DATA_H = SRC / "edge" / "test_data.h"


def scores(y, p):
    tn, fp, fn, tp = confusion_matrix(y, p, labels=[0, 1]).ravel().tolist()
    return (precision_score(y, p, zero_division=0), recall_score(y, p, zero_division=0),
            f1_score(y, p, zero_division=0), tp, fp, fn, tn)


def row(name, y, p):
    pr, rc, f1, tp, fp, fn, tn = scores(y, p)
    return f"| {name} | {pr:.3f} | {rc:.3f} | {f1:.3f} | {tp} | {fp} | {fn} | {tn} |"


def test_data_h_rows():
    """Features + shock_label of the rows of edge/test_data.h (generated from the test split)."""
    rows = re.findall(r"^\s*\{([^{}]*)\}\s*,?\s*$", TEST_DATA_H.read_text(encoding="utf-8"), re.M)
    vals = [[v.strip().rstrip("f") for v in r.split(",")] for r in rows]
    X = np.array([[float(v) for v in r[:4]] for r in vals])
    y = np.array([int(r[4]) for r in vals])
    return X, y


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="run on VALIDATION, print, write nothing")
    ap.add_argument("--force", action="store_true", help="overwrite results_edge_v2_test.md (same numbers only)")
    a = ap.parse_args()
    split = "val" if a.dry_run else "test"
    if not a.dry_run and OUT.exists() and not a.force:
        sys.exit(f"{OUT.name} exists: the test split was already used once. Not running again (see --force).")

    header = (SRC / "edge" / "model_edge.h").read_text(encoding="utf-8")
    if "#define EDGE_MODEL_IS_STUB    0" not in header:
        sys.exit("edge/model_edge.h is still the stub: run ia/quantization/export_edge_model.py first")
    need = ["edge_shock_baseline_v2.joblib", "edge_shock_advanced_v2.joblib", "edge_shock_reference_rf100_v2.joblib"]
    missing = [n for n in need if not (MODELS / n).exists()]
    if missing:
        sys.exit(f"missing models {missing}: run ia/training/train_edge_v2.py first")
    base, comp, ref = (joblib.load(MODELS / n) for n in need)

    df = dio.load("v2")
    d = df[df.split == split]
    X, y = d[FEATURES].to_numpy(dtype=float), d.shock_label.to_numpy()
    p_comp = comp.predict(X)
    p_c = exp.c_predict(SRC / "edge" / "model_edge.h", X)
    same = int((p_c == p_comp).sum())
    if a.dry_run:                          # test_data.h rows come from TEST: never scored in a dry run
        h_line = "- `edge/test_data.h` (test rows): skipped in the dry run."
    else:
        Xh, yh = test_data_h_rows()
        p_h = exp.c_predict(SRC / "edge" / "model_edge.h", Xh)
        h_line = (f"- The {len(yh)} rows of `edge/test_data.h` (balanced: normal / shock / fault): "
                  f"accuracy against `shock_label` **{(p_h == yh).mean():.3f}** ({int((p_h == yh).sum())}/{len(yh)}). "
                  "The ESP32 replay (task D2) must print the same value; Wokwi timing stays [I].")

    head = "| Model | Precision | Recall | F1 | TP | FP | FN | TN |\n|---|---|---|---|---|---|---|---|"
    lines = [f"# Edge shock detector on dataset v2, {'TEST' if split == 'test' else 'VALIDATION (dry run)'} split "
             "(task B2, final evaluation)", "",
             f"Generated by `02_Code_Source/ia/training/evaluate_edge_test.py` on "
             f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M} UTC, scikit-learn {sklearn.__version__}. "
             f"Models fit on train only; every choice made on validation before this run; the {split} split "
             f"({len(d)} rows, {int(y.sum())} shocks) is used **once**. Values are [M] on synthetic data "
             "(see the \"Limites de la simulation\" box). Truth = `shock_label`. "
             f"dataset_v2.csv md5 `{hashlib.md5((dio.DATA / 'dataset_v2.csv').read_bytes()).hexdigest()}`.", "",
             "## Shock detector", "", head,
             row(f"current firmware rule peak_g >= {SHOCK_G_DEFAULT}", y, (d.peak_g >= SHOCK_G_DEFAULT).astype(int)),
             row("baseline: logistic regression", y, base.predict(X)),
             row("**deployed: compressed random forest (8 trees, depth 6)**", y, p_comp),
             row("reference: random forest (100 trees, full depth), information only", y, ref.predict(X)), "",
             f"Compression loss on {split} (F1 reference − F1 compressed): "
             f"**{f1_score(y, ref.predict(X)) - f1_score(y, p_comp):+.3f}** [M], for information. The decision used "
             "the validation value (`results_edge_v2_val.md`), not this one.", "",
             "## Exported C model (`edge/model_edge.h`, compiled on this PC)", "",
             f"- Same predictions as scikit-learn on the {split} split: **{same}/{len(d)}** [M].",
             h_line, "",
             "## Not measured here", "",
             "- Flash/RAM and inference time on the ESP32: task D1 (PlatformIO, Wokwi `micros()`), *pending*.",
             "- Real hardware and real vibration data: not available (synthetic data, simulation only).",
             "- int8 quantization: not applied (README P25).", ""]
    text = "\n".join(lines)
    print(text)
    if same != len(d):
        sys.exit("FAIL: the C model disagrees with scikit-learn")
    if a.dry_run:
        print("DRY RUN on validation: nothing written.")
        return
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(dio.ROOT)}")


if __name__ == "__main__":
    main()
