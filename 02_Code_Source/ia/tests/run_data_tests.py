"""Data pipeline test suite (no pytest needed).  Run from anywhere:  python 02_Code_Source/ia/tests/run_data_tests.py
Exit code 0 = all tests pass. Each test prints PASS/FAIL with a reason.

Covers: v1, v2 and v3 byte-reproducibility (line endings normalised), schema validation through dataset_io, leakage
(sequence/time/temperature/inputs), v2 and v3 stratification (fault types, variants), class balance, feature vectors (45),
regeneration of test_vectors_extra.json, the shared loader rejecting a corrupted file, and the Fog study script.
v3 (Jalon 3 B1): one row = one telemetry, rows are contract telemetry messages, firmware flags, the last-window and
alpha > 0 variants, the contract v3 telemetry vectors. The v3 CSVs are git-ignored: run generate_v3.py (3 times, see its docstring) before this suite.
"""
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path
import numpy as np
import pandas as pd

IA = Path(__file__).resolve().parents[1]
GEN, PRE, EVAL = IA / "dataset_generation", IA / "data_preprocessing", IA / "evaluation"
ROOT = IA.parents[1]
DATA = ROOT / "04_Donnees"
sys.path.insert(0, str(PRE)); sys.path.insert(0, str(GEN))
import dataset_io as dio

RESULTS = []


def test(fn):
    try:
        msg = fn() or ""
        RESULTS.append((fn.__name__, True, msg)); print(f"PASS {fn.__name__} {msg}")
    except Exception as e:                       # noqa: BLE001  report every failure, keep going
        RESULTS.append((fn.__name__, False, str(e))); print(f"FAIL {fn.__name__}: {e}")
    return fn


def run(args, cwd):
    r = subprocess.run([sys.executable, *args], cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError(f"{' '.join(args)} exited {r.returncode}: {(r.stdout + r.stderr)[-800:]}")
    return r.stdout


def norm_md5(p):
    return hashlib.md5(Path(p).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def same_csv(a, b, rtol=1e-9):
    """Byte-identical (line endings normalised) -> 'identical'; else same shape/text columns and numeric
    columns within rtol -> 'within rtol' (float round-off between numpy/BLAS builds, README P9); else None."""
    if norm_md5(a) == norm_md5(b):
        return "identical"
    da, db = pd.read_csv(a), pd.read_csv(b)
    if da.shape != db.shape or list(da.columns) != list(db.columns):
        return None
    for col in da.columns:
        if pd.api.types.is_numeric_dtype(da[col]) and pd.api.types.is_numeric_dtype(db[col]):
            if not np.allclose(da[col].to_numpy(float), db[col].to_numpy(float), rtol=rtol, atol=0, equal_nan=True):
                return None
        elif not da[col].astype(str).equals(db[col].astype(str)):
            return None
    return f"within rtol {rtol:g}"


TMP = Path(tempfile.mkdtemp(prefix="infrasense_tests_"))


@test
def v1_reproducible():
    run(["generate_v1.py", "--out", str(TMP / "v1.csv")], GEN)
    how = same_csv(TMP / "v1.csv", DATA / "dataset_v1.csv")
    assert how, "regenerated v1 differs from 04_Donnees/dataset_v1.csv (beyond float round-off)"
    return f"(v1 regenerated {how})"


@test
def v2_reproducible():
    run(["generate_v2.py", "--out", str(TMP / "v2.csv")], GEN)
    how = same_csv(TMP / "v2.csv", DATA / "dataset_v2.csv", rtol=1e-9)    # same policy as v1 (float round-off, README P9)
    assert how, "regenerated v2 differs from 04_Donnees/dataset_v2.csv (beyond float round-off)"
    assert norm_md5(TMP / "v2_sequences.csv") == norm_md5(DATA / "dataset_v2_sequences.csv"), "regenerated v2 sequences differ"
    return f"(v2 regenerated {how}; sequences identical)"


@test
def schema_v1_v2():
    for v in ("v1", "v2"):
        df = dio.load(v)
        assert list(df.columns) == [c["name"] for c in dio.schema(v)["columns"]]
    assert [c["name"] for c in dio.schema("v1")["columns"]] == [c["name"] for c in dio.schema("v2")["columns"]], "v1/v2 column lists differ"
    return "(both files match their schema; same 18 columns)"


@test
def loader_rejects_corruption():
    df = pd.read_csv(DATA / "dataset_v2.csv")
    bad = [df.assign(regime=df.regime.replace("healthy", "normal")),
           df.assign(state_label=0),
           df[[c for c in df.columns if c != "rh"]],
           df.assign(crack_mm=df.crack_mm.where(df.index != 0, 12.0))]
    for b in bad:
        try: dio.validate(b, dio.schema("v2"))
        except ValueError: continue
        raise AssertionError("a corrupted dataset passed validation")
    try: dio.xy(df, with_crack=True); return "(4 corruptions rejected)"
    except AssertionError as e: raise AssertionError(f"xy rejected valid inputs: {e}")


def leakage(v, t_tol=0.0):
    df = dio.load(v); seq = df.groupby("seq_id").split.nunique()
    assert (seq == 1).all(), "sequence in two splits"
    t = pd.to_datetime(df.ts_ms, unit="ms")
    for b, g in df.assign(t=t).groupby("bldg"):
        r = g.groupby("split").t.agg(["min", "max"])
        for a, c in (("train", "val"), ("val", "test")):
            gap = (r.loc[c, "min"] - r.loc[a, "max"]).total_seconds() / 86400
            assert gap >= 2, f"{v} {b}: gap {a}->{c} {gap:.2f} d"
            assert r.loc[a, "max"] < r.loc[c, "min"], f"{v} {b}: splits overlap in time"
    tr = df[df.split == "train"].t_c
    for s in ("val", "test"):
        d = df[df.split == s].t_c
        assert tr.min() - t_tol <= d.min() and d.max() <= tr.max() + t_tol, f"{v} {s}: temperature extrapolation"
    sch = dio.schema(v); assert not set(sch["forbidden_inputs"]) & set(sch["model_inputs_default"])
    for c in ("f_healthy_hz", "d_true", "rh", "fault_type", "state_label"): assert c in sch["forbidden_inputs"], c


@test
def leakage_v1():
    leakage("v1"); return "(splits disjoint, gaps >= 2 d, no extrapolation, inputs clean)"


@test
def leakage_v2():
    leakage("v2")
    sq = dio.load_sequences("v2")
    assert "variant" not in dio.schema("v2")["model_inputs_default"]
    return "(same checks; sequence metadata not an input)"


def stratification(v):
    df, sq = dio.load(v), dio.load_sequences(v)
    kinds = ["stuck", "dropout", "spike", "drift", "crack_oor", "crack_stuck"]
    ct = pd.crosstab(df.fault_type, df.split)
    for s in ("train", "val", "test"):
        for k in kinds:
            assert ct.loc[k, s] >= 15, f"{s}: {k} only {ct.loc[k, s]} rows"
        q = sq[sq.split == s]
        for var in ("benign_crack", "no_crack_gauge"):
            for b in ("building1", "building2"):
                assert ((q.variant == var) & (q.bldg == b)).any(), f"{s}/{b}: no {var}"
    eps = pd.DataFrame([(r.split, tok.split("@")[0]) for r in sq[sq.fault_episodes != ""].itertuples()
                        for tok in r.fault_episodes.split(";")], columns=["split", "kind"])
    per = pd.crosstab(eps.kind, eps.split)
    assert (per.nunique(axis=0) == 1).all(), f"fault episode pool not balanced per split:\n{per}"
    return f"(min fault rows/type/split = {int(ct.loc[kinds].min().min())}; episodes per type: " + \
           ", ".join(f"{s} {int(per[s].iloc[0])}" for s in ("train", "val", "test")) + ")"


@test
def v2_stratification():
    return stratification("v2")


@test
def v2_decoupling_effective():
    df = dio.load("v2").merge(dio.load_sequences("v2")[["seq_id", "variant"]], on="seq_id")
    nf = df[df.fault_type == "none"]
    assert (nf[nf.variant == "benign_crack"].d_true == 0).all()
    noc = nf[(nf.variant == "no_crack_gauge") & (nf.state_label == 2)].crack_mm.mean()
    dmg = nf[(nf.variant == "none") & (nf.state_label == 2)].crack_mm.mean()
    ben = nf[nf.variant == "benign_crack"].groupby("seq_id").crack_mm.agg(lambda s: s.iloc[-6:].mean() - s.iloc[:6].mean()).mean()
    assert dmg - noc > 0.25, "no_crack_gauge sequences still show the crack opening"
    assert ben > 0.25, "benign_crack sequences do not open"
    return f"(Danger crack_mm: normal {dmg:.2f} vs no-gauge {noc:.2f} mm; benign opening {ben:.2f} mm)"


@test
def class_balance():
    out = []
    for v in ("v1", "v2", "v3"):
        df = dio.load(v)
        for s in ("val", "test"):
            d = df[df.split == s]
            for name, n in (("state1", (d.state_label == 1).sum()), ("state2", (d.state_label == 2).sum()),
                            ("shock", d.shock_label.sum()), ("fault", (d.fault_type != "none").sum())):
                assert n >= 30, f"{v} {s} {name}: {n} rows"
        out.append(f"{v}: test state0 {100 * (df[df.split == 'test'].state_label == 0).mean():.0f} %")
    return "(" + "; ".join(out) + ")"


@test
def feature_vectors():
    out = run(["check_vectors.py"], PRE)
    line = [l for l in out.splitlines() if l.startswith("SUMMARY")][-1]
    assert "0 FAIL" in line, line
    return f"({line.strip()})"


@test
def test_vectors_extra_stable():
    p = PRE / "test_vectors_extra.json"; before = p.read_bytes()
    run(["make_test_vectors_extra.py"], GEN)
    after = p.read_bytes()
    if after != before:
        p.write_bytes(before); raise AssertionError("make_test_vectors_extra.py changed test_vectors_extra.json (restored)")
    return "(39 vectors regenerated identical)"


@test
def edge_test_data_h():
    import make_test_data_h as M
    committed = (IA.parent / "edge" / "test_data.h").read_text(encoding="utf-8")
    run(["make_test_data_h.py", "--out", str(TMP / "t.h")], GEN)
    assert (TMP / "t.h").read_text(encoding="utf-8") == committed, "committed test_data.h is stale: re-run make_test_data_h.py"
    rows = M.parse(committed)
    df = dio.load("v2"); codes = {v: k for k, v in M.FAULT_CODES.items()}
    for r in rows:
        f, (shock, ft, state, cls, sid) = r[:4], r[4:]
        c = df[(df.seq_id == sid)]
        assert (c.split == "test").all(), f"seq {sid} is not in the test split"
        m = c[np.isclose(c.rms_g, f[0], rtol=1e-6, atol=1e-12) & np.isclose(c.f_hz, f[3], rtol=1e-6, atol=1e-9)
              & np.isclose(c.peak_g, f[1], rtol=1e-6, atol=1e-12) & np.isclose(c.crest, f[2], rtol=1e-6, atol=1e-9)]
        assert len(m) >= 1, f"row of seq {sid} not found in dataset_v2.csv"
        # degenerate windows (stuck/dropout) share identical features: accept if one matching row has these labels
        ok = ((m.shock_label == shock) & (m.fault_type == codes[ft]) & (m.state_label == state)).any()
        assert ok, f"labels differ for seq {sid}"
    cls = pd.Series([r[7] for r in rows]).value_counts()
    assert cls.nunique() == 1 and len(cls) == 3, f"classes not balanced: {cls.to_dict()}"
    assert {r[5] for r in rows if r[7] == 2} == set(range(1, 7)), "not every fault type exported"
    r = subprocess.run([sys.executable, "make_test_data_h.py", "--flash-budget-kb", "0.5", "--out", str(TMP / "x.h")],
                       cwd=GEN, capture_output=True, text=True)
    assert r.returncode != 0 and "budget" in (r.stdout + r.stderr), "flash budget guard did not fire"
    return f"({len(rows)} rows match the CSV, test split only, 3 balanced classes, 6 fault types, budget guard works)"


@test
def fog_study_runs():
    out = run([str(EVAL / "fog_aggregation_study.py"), "--version", "v2", "--out", str(TMP / "fog.md")], EVAL)
    sel = [l for l in out.splitlines() if l.startswith("**Selected")]
    assert sel, "no strategy met the selection rule"
    committed = (DATA / "dataset_documentation" / "fog_aggregation_results_v2.md").read_text(encoding="utf-8")
    assert (TMP / "fog.md").read_text(encoding="utf-8") == committed, "committed Fog results are stale: re-run the study"
    return "(" + sel[0].strip("*") + "; committed results up to date)"


# ---------------------------------------------------------------- dataset v3 (Jalon 3 task B1)
V3_FILES = {"v3": [], "v3_last": ["--spectra", "last"], "v3_alpha_pos": ["--alpha-pos"]}
TELEMETRY_FIELDS = ["bldg", "seq", "ts_ms", "t_c", "rh", "crack_mm", "rms_g", "peak_g", "crest", "f_hz", "flags"]


@test
def v3_reproducible():
    out = []
    for v, args in V3_FILES.items():
        local = DATA / f"dataset_{v}.csv"
        assert local.exists(), f"{local.name} missing: run generate_v3.py {' '.join(args)} (git-ignored file)"
        run(["generate_v3.py", *args, "--out", str(TMP / f"{v}.csv")], GEN)
        assert norm_md5(TMP / f"{v}.csv") == norm_md5(local), f"regenerated {v} differs from 04_Donnees/{local.name}"
        assert norm_md5(TMP / f"{v}_sequences.csv") == norm_md5(DATA / f"dataset_{v}_sequences.csv"), f"{v} sequences differ"
        out.append(v)
    assert (TMP / "v3_schema.json").read_text(encoding="utf-8") == (DATA / "dataset_v3_schema.json").read_text(encoding="utf-8"), \
        "committed dataset_v3_schema.json is stale: re-run generate_v3.py"
    return f"({', '.join(out)} + sequences regenerated identical; committed schema up to date)"


@test
def schema_v3():
    names = [c["name"] for c in dio.schema("v3")["columns"]]
    for v in V3_FILES:
        assert list(dio.load(v).columns) == names, f"{v} columns differ from the v3 schema"
    assert all(f in names for f in TELEMETRY_FIELDS), "a telemetry field is missing"
    v2 = [c["name"] for c in dio.schema("v2")["columns"]]
    assert set(names) - set(v2) == {"seq", "flags"} and not set(v2) - set(names), "v3 = v2 columns + seq + flags"
    assert "seq" in dio.schema("v3")["forbidden_inputs"] and "flags" not in dio.schema("v3")["model_inputs_default"]
    bad = pd.read_csv(DATA / "dataset_v3.csv", nrows=2000)
    try: dio.validate(bad.assign(flags=999), dio.schema("v3")); raise AssertionError("flags 999 accepted")
    except ValueError: pass
    return f"(3 files match the v3 schema; {len(names)} columns = telemetry fields + v2 labels)"


@test
def v3_rows_are_telemetries():
    sys.path.insert(0, str(IA.parent / "scripts")); import validate_contract as vc
    sys.path.insert(0, str(GEN)); import generate_v3 as G3
    df = dio.load("v3")
    step = df.groupby("seq_id").ts_ms.diff().dropna()
    assert (step == 10240).all(), "rows of a sequence are not 10.24 s apart"
    assert (df.groupby("seq_id").seq.diff().dropna() == 1).all(), "telemetry counter does not step by 1"
    pick = df[(df["flags"] != 0) | (df.fault_type != "none") | (df.index % 7 == 0)]
    bad = [r["seq"] for r in pick.to_dict("records") if vc.validate("telemetry", G3.to_telemetry(r), r["bldg"])]
    assert not bad, f"{len(bad)} rows are not valid telemetry messages (first seq {bad[0]})"
    fl = df["flags"]
    assert (((fl & 1) > 0) == (df.fault_type == "dropout")).all(), "bit 0 must mark exactly the dropout rows"
    assert (((fl & 4) > 0) == df.crack_mm.map(G3.crack_at_rail)).all(), "bit 2 must mark the gauge rail readings"
    last_rule = (df.peak_g >= 0.05) & ((fl & 1) == 0)
    assert ((fl & 16) > 0)[last_rule].all(), "bit 4 must be set when the last window breaks the 0.05 g firmware rule"
    assert (((fl & 16) > 0) & ~last_rule).sum() <= 0.01 * len(df), "bit 4 without a last-window shock should be rare (OR over windows)"
    return f"({len(pick)} rows validated by validate_contract.py; 10.24 s spacing; flags follow firmware.ino)"


@test
def leakage_v3():
    for v in V3_FILES: leakage(v, t_tol=0.5)
    return "(3 files: splits disjoint, gaps >= 2 d, temperature within 0.5 degC of train, inputs clean)"


@test
def v3_stratification():
    for v in V3_FILES: msg = stratification(v)
    n = dio.load("v3").split.value_counts()
    assert n.min() >= 1000, f"fewer than 1000 rows in a split: {n.to_dict()}"
    return msg[:-1] + f"; rows per split {n['train']}/{n['val']}/{n['test']})"


@test
def v3_variants():
    g, a, p = dio.load("v3"), dio.load("v3_last"), dio.load("v3_alpha_pos")
    assert all(a[c].equals(g[c]) for c in a.columns if c != "f_hz"), "v3_last must differ from v3 only in f_hz"
    for v in ("v3_last", "v3_alpha_pos"):
        assert norm_md5(DATA / f"dataset_{v}_sequences.csv") == norm_md5(DATA / "dataset_v3_sequences.csv"), f"{v}: design differs"
    def err(d):
        v = d[(d.fault_type == "none") & (d.shock_label == 0) & (d.f_hz > 0)]
        return float((v.f_hz - v.f_healthy_hz * (1 - v.d_true)).std())
    ea, eg = err(a), err(g)
    assert eg < ea, "averaging 4 spectra (v3) should reduce the f_hz error of the last window (v3_last)"
    slopes = []
    for d, sign in ((a, -1), (p, 1)):
        h = d[(d.split == "train") & (d.state_label == 0) & (d.fault_type == "none") & (d.shock_label == 0) & (d.f_hz > 0)]
        for b, gg in h.groupby("bldg"):
            s_ = np.polyfit(gg.t_c, gg.f_hz, 1)[0]; slopes.append(s_)
            assert np.sign(s_) == sign, f"{b}: fitted slope sign {s_:+.4f} != expected {sign:+d}"
    return f"(f_hz error std: last window {ea:.3f} -> 4-spectra average {eg:.3f} Hz; alpha_pos slopes > 0; same design)"


@test
def test_vectors_telemetry_stable():
    p = PRE / "test_vectors_telemetry.json"; before = p.read_bytes()
    run(["make_test_vectors_telemetry.py"], GEN)
    if p.read_bytes() != before:
        p.write_bytes(before); raise AssertionError("make_test_vectors_telemetry.py changed test_vectors_telemetry.json (restored)")
    return "(14 contract v3 telemetry vectors regenerated identical)"


@test
def fog_study_v3_runs():
    out = []
    for v in V3_FILES:
        r = run([str(EVAL / "fog_aggregation_study.py"), "--version", v, "--out", str(TMP / f"fog_{v}.md")], EVAL)
        committed = (DATA / "dataset_documentation" / f"fog_aggregation_results_{v}.md").read_text(encoding="utf-8")
        assert (TMP / f"fog_{v}.md").read_text(encoding="utf-8") == committed, f"committed Fog results {v} are stale"
        out.append(f"{v}: " + [l for l in r.splitlines() if l.startswith("**Selected")][0].split("`")[1])
    return "(" + "; ".join(out) + "; committed results up to date)"


if __name__ == "__main__":
    bad = [n for n, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} tests passed" + (f"; FAILED: {bad}" if bad else ""))
    sys.exit(1 if bad else 0)
