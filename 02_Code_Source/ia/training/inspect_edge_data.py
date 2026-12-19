
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "data_preprocessing"))
import dataset_io as dio      # noqa: E402  shared loader: validates the CSV against its schema
import params_loader          # noqa: E402  contract feature order (rms_g, peak_g, crest, f_hz)

EDGE_FEATURES = ["rms_g", "peak_g", "crest", "f_hz"]     # same list as train_edge_v2.py
LABELS = ["shock_label", "fault_type", "state_label"]
MIN_GAP_DAYS = 2                                         # dataset documentation: >= 2-day gap between splits
TEST_DATA_H = dio.ROOT / "02_Code_Source" / "edge" / "test_data.h"

results = []


def check(name, ok, detail=""):
    """Record one check and print it as PASS/FAIL."""
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))


def main():
    df = dio.add_flags(dio.load("v2"))        # load() raises an error if the CSV does not match its schema
    sch = dio.schema("v2")
    print(f"dataset_v2.csv: {len(df)} rows, {df.seq_id.nunique()} sequences\n")

    # 1. features
    check("feature order = contract order (params_loader.FEATURE_ORDER)",
          EDGE_FEATURES == params_loader.FEATURE_ORDER, ", ".join(EDGE_FEATURES))
    check("features are allowed model inputs (schema)",
          set(EDGE_FEATURES) <= set(sch["model_inputs_default"]))
    check("no feature is a forbidden input (labels, ids, split, d_true...)",
          not set(EDGE_FEATURES) & set(sch["forbidden_inputs"]))

    # 2. missing values
    n_nan = int(df[EDGE_FEATURES + LABELS].isna().sum().sum())
    check("no missing value in features and labels", n_nan == 0, f"{n_nan} missing")

    # 3. splits
    sizes = df.split.value_counts()
    check("3 splits, each >= 1000 rows (CdC 4.3)",
          set(sizes.index) == {"train", "val", "test"} and (sizes >= 1000).all(),
          ", ".join(f"{s} {sizes[s]}" for s in ["train", "val", "test"]))
    check("every sequence lies in one split only", (df.groupby("seq_id").split.nunique() == 1).all())
    t = df.groupby("split").ts_ms.agg(["min", "max"])
    day = 24 * 3600 * 1000
    gap_tv = (t.loc["val", "min"] - t.loc["train", "max"]) / day
    gap_vt = (t.loc["test", "min"] - t.loc["val", "max"]) / day
    check(f"time order train < val < test, gaps >= {MIN_GAP_DAYS} days",
          gap_tv >= MIN_GAP_DAYS and gap_vt >= MIN_GAP_DAYS,
          f"train->val {gap_tv:.1f} d, val->test {gap_vt:.1f} d")

    # 4. identical feature rows across splits (degenerate all-zero windows excluded: they are identical by nature)
    x = df[EDGE_FEATURES].round(9)
    real = df.rms_g > 1e-6
    key = x[real].apply(tuple, axis=1)
    tr_keys = set(key[df[real].split == "train"])
    shared = {s: int(key[df[real].split == s].isin(tr_keys).sum()) for s in ["val", "test"]}
    check("no non-degenerate feature row of train repeated in val/test",
          sum(shared.values()) == 0, f"val {shared['val']}, test {shared['test']}")

    # 5. label counts (counts only, no score)
    print("\nlabel counts per split (no model involved):")
    print(df.groupby("split")[["shock_label", "is_fault"]].sum().astype(int)
            .assign(rows=sizes).loc[["train", "val", "test"]].to_string())
    check("every split contains shocks and faults",
          (df.groupby("split").shock_label.sum() > 0).all() and (df.groupby("split").is_fault.sum() > 0).all())

    # 6. test_data.h: the last number of each data row is seq_id
    rows = re.findall(r"^\s*\{.*?,\s*(\d+)\}\s*,?\s*$", TEST_DATA_H.read_text(encoding="utf-8"), re.M)
    ids = {int(r) for r in rows}
    test_ids = set(df[df.split == "test"].seq_id)
    check("test_data.h rows come from TEST sequences only",
          len(rows) > 0 and ids <= test_ids, f"{len(rows)} rows, {len(ids)} sequences")

    print(f"\n{sum(results)}/{len(results)} checks PASS")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())