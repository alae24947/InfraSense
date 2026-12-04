"""Dataset generator v1 (ALA-4 + ALA-5). One command:  python generate_v1.py
Every row = one raw 256-sample window -> shared features(). Split + leakage checks run automatically.
"""
import argparse, importlib.util, json, sys
from pathlib import Path
import numpy as np, pandas as pd
from scipy.signal import lfilter
import gen_config as C

HERE = Path(__file__).resolve().parent
CODE = HERE.parents[1]                                   # 02_Code_Source
PRE = CODE / "ia" / "data_preprocessing"
sys.path.insert(0, str(PRE))
import params_loader
PARAMS = params_loader.load()


def _load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


def _as_dict(r):
    if isinstance(r, dict): return {k: float(r[k]) for k in params_loader.FEATURE_ORDER}
    if hasattr(r, "_asdict"): return _as_dict(r._asdict())
    return dict(zip(params_loader.FEATURE_ORDER, map(float, r)))


def get_features(mode, rng):
    ref = _load(PRE / "features_reference.py").features
    repo = None
    if mode in ("auto", "repo") and (PRE / "features.py").exists():
        try: repo = _load(PRE / "features.py").features
        except Exception as e: print(f"WARNING: repo features.py failed to import: {e}")
    if mode == "repo" and repo is None: sys.exit("features.py unusable (see README, step 1: path fix)")
    if repo is None:
        print("WARNING: using features_reference.py (repo features.py not used). Not valid for final hand-off.")
        return ref
    for _ in range(25):                                   # parity check repo vs reference
        x = rng.normal(0, 0.005, C.WINDOW) + 0.004 * np.sin(2 * np.pi * rng.uniform(2, 15) * np.arange(C.WINDOW) / C.FS_HZ)
        a, b = _as_dict(repo(x)), ref(x)
        ok = all(abs(a[k] - b[k]) <= PARAMS["tol_rel"][k.replace("_g", "")] * max(abs(b[k]), 1e-12) for k in ("rms_g", "peak_g", "crest")) \
             and abs(a["f_hz"] - b["f_hz"]) <= PARAMS["tol_f_hz"]
        if not ok: sys.exit(f"PARITY FAIL repo features.py vs reference: {a} vs {b}")
    print("features.py parity with reference: OK")
    return lambda x: _as_dict(repo(x))


def resonator(rng, f, n=C.WINDOW, zeta=C.ZETA, fs=C.FS_HZ):
    w = 2 * np.pi * f / fs; r = np.exp(-zeta * w); th = w * np.sqrt(1 - zeta ** 2)
    e = rng.standard_normal(n + 800)
    x = lfilter([1.0], [1.0, -2 * r * np.cos(th), r * r], e)[800:]
    return x / x.std()


def f_healthy(b, T): return b["f0_hz"] * (1 + b["slope_pct_per_degC"] / 100 * (T - C.T_REF_C))


def make_window(rng, f, shock_peak=None, disturbed=False):
    A = C.SIGNAL_RMS_G * np.exp(rng.normal(0, C.SIGNAL_RMS_LOGSTD))
    x = A * resonator(rng, f)
    noise = C.MPU_NOISE_RMS_G * (C.DISTURBANCE_GAIN if disturbed else 1.0)
    x = x + rng.normal(0, noise, C.WINDOW)
    if shock_peak:
        n0 = int(rng.integers(20, 180)); t = np.arange(C.WINDOW - n0) / C.FS_HZ
        s = np.exp(-t / C.SHOCK_TAU_S) * np.sin(2 * np.pi * f * t + rng.uniform(0, 6.28))
        x[n0:] += shock_peak * s * rng.choice([-1, 1])
    return x


def temperature(rng, day_float, off):
    h = (day_float % 1) * 24
    return (C.T_MEAN + C.T_SEASON * np.sin(2 * np.pi * (day_float - C.T_SEASON_PHASE_DAY) / 365)
            + C.T_DAILY * np.sin(2 * np.pi * (h - C.T_DAILY_PHASE_H) / 24) + off + rng.normal(0, C.T_NOISE_STD))


def schedule(rng):
    """Per building: blocks in time order, sequence types shuffled INSIDE each block."""
    plan, span = {}, C.TIMELINE_DAYS - 2 * C.BLOCK_GAP_DAYS
    for bname in C.BUILDINGS:
        t0, items = 0.0, []
        for split in ("train", "val", "test"):
            width = span * C.BLOCK_FRACTIONS[split]
            types = [t for t, n in C.SPLIT_SEQS[split].items() for _ in range(n)]
            rng.shuffle(types)
            slot = width / len(types)
            for i, t in enumerate(types):
                items.append((split, t, t0 + (i + 0.1) * slot + rng.uniform(0, 0.3 * slot)))
            t0 += width + C.BLOCK_GAP_DAYS
        plan[bname] = items
    return plan


def fault_rows(rng, n):
    kinds, probs = list(C.FAULT_TYPES), np.array([C.FAULT_TYPES[k][1] for k in C.FAULT_TYPES])
    mark = [None] * n
    for _ in range(int(rng.integers(C.FAULT_EPISODES[0], C.FAULT_EPISODES[1] + 1))):
        L = int(rng.integers(C.FAULT_EPISODE_LEN[0], C.FAULT_EPISODE_LEN[1] + 1)); s = int(rng.integers(0, n - L))
        k = str(rng.choice(kinds, p=probs / probs.sum()))
        for i in range(s, s + L): mark[i] = k
    return mark


def build(seed, feat):
    rng = np.random.default_rng(seed)
    rng_extra = np.random.default_rng(seed + 1000)
    start = pd.Timestamp(C.START_DATE, tz="UTC"); rows = []; sid = 0
    for bname, items in schedule(rng).items():
        b = C.BUILDINGS[bname]
        for split, reg, day0 in items:
            sid += 1; n = C.ROWS_PER_SEQ[reg]; off = rng.normal(0, C.T_SEQ_OFFSET_STD)
            base = max(0.05, rng.normal(C.CRACK_BASE_MEAN, C.CRACK_BASE_STD)); drift = 0.0
            dmax = rng.uniform(*C.CRACK_DMAX_RANGE); fmark = fault_rows(rng, n) if reg == "sensor_fault" else [None] * n
            decoupled_thermal = (reg == "healthy") and (rng_extra.random() < C.DECOUPLED_THERMAL_PROB)
            decoupled_no_crack = (reg == "crack_progression") and (rng_extra.random() < C.DECOUPLED_NO_CRACK_PROB)
            drift_step = 0
            for i in range(n):
                day = day0 + i * C.ROW_SPACING_MIN / 1440.0
                T = temperature(rng, day, off); fh = f_healthy(b, T)
                rh = round(float(np.clip(C.RH_BASE - (T - C.T_REF_C) + rng_extra.normal(0, C.RH_NOISE_STD), 0.0, 100.0)), 1)
                d = dmax * (i / (n - 1)) ** C.CRACK_SHAPE if reg == "crack_progression" else 0.0
                d_true = round(float(d), 6)
                fd = fh * (1 - d)
                shock = (reg == "shock" and rng.random() < C.SHOCK_ROW_PROB) or (reg == "crack_progression" and rng.random() < C.SHOCK_IN_CRACK_PROB)
                pk = None
                if shock:
                    pk = rng.uniform(*(C.SHOCK_WEAK if rng.random() < C.SHOCK_WEAK_FRACTION else C.SHOCK_STRONG))
                x = make_window(rng, fd, pk, disturbed=rng.random() < C.DISTURBANCE_PROB)
                drift += rng.normal(0, C.CRACK_DRIFT_MM)
                thermal_k = C.DECOUPLED_THERMAL_MM_PER_C if decoupled_thermal else C.CRACK_THERMAL_MM_PER_C
                dmg_crack = 0.0 if decoupled_no_crack else C.CRACK_PER_DAMAGE_MM * d
                crack = base + dmg_crack + thermal_k * (T - C.T_REF_C) + drift + rng.normal(0, C.CRACK_NOISE_MM)
                ft, fs_ = fmark[i], ""
                if ft != "drift":
                    drift_step = 0
                if ft:
                    fs_ = C.FAULT_TYPES[ft][0]
                    if ft == "stuck": x = np.full(C.WINDOW, 0.98)
                    elif ft == "dropout": x = np.zeros(C.WINDOW)
                    elif ft == "spike":
                        for j in rng.choice(C.WINDOW, int(rng.integers(1, 4)), replace=False):
                            x[j] += rng.choice([-1, 1]) * rng.uniform(*C.SPIKE_G)
                    elif ft == "drift":
                        drift_step += 1
                        crack = float(np.clip(crack + C.CRACK_FAULT_DRIFT_STEP_MM * drift_step,
                                              C.CRACK_RANGE_MM[0] + 0.05, C.CRACK_RANGE_MM[1] - 0.05))
                    elif ft == "crack_oor": crack = float(rng.choice(C.CRACK_RANGE_MM))
                    elif ft == "crack_stuck": crack = base + 0.1   # frozen reading (indistinguishable without history)
                f = feat(x)
                state = 2 if d_true >= C.D_DANGER else 1 if d_true >= C.D_SURVEILLANCE else 0
                ts_ms = int((start + pd.Timedelta(days=day)).timestamp() * 1000)
                rows.append(dict(seq_id=sid, bldg=bname, ts_ms=ts_ms, t_c=round(T, 2), rh=rh,
                                 crack_mm=round(max(crack, 0.0), 3),
                                 rms_g=f["rms_g"], peak_g=f["peak_g"], crest=f["crest"], f_hz=round(f["f_hz"], 4),
                                 f_healthy_hz=round(fh, 4), regime=reg,
                                 fault_type=ft or "none", fault_sensor=fs_ or "none",
                                 shock_label=int(shock), state_label=state, split=split, d_true=d_true))
    return pd.DataFrame(rows)[C.COLUMNS]


def run_checks(df):
    err = []
    if list(df.columns) != C.CONTRACT_COLUMNS:
        err.append(f"output columns differ from contract: got {list(df.columns)} != expected {C.CONTRACT_COLUMNS}")
    g = df.groupby("seq_id")["split"].nunique()
    if (g > 1).any(): err.append("a seq_id appears in two splits")
    df = df.assign(t=pd.to_datetime(df["ts_ms"], unit="ms", utc=True))
    for bname, d in df.groupby("bldg"):
        r = d.groupby("split")["t"].agg(["min", "max"])
        for a, b in (("train", "val"), ("val", "test")):
            gap = (r.loc[b, "min"] - r.loc[a, "max"]).total_seconds() / 86400
            if gap < C.MIN_GAP_DAYS: err.append(f"{bname}: gap {a}->{b} = {gap:.2f} d < {C.MIN_GAP_DAYS}")
    for s in ("train", "val", "test"):
        d = df[df.split == s]
        if set(d.bldg) != set(C.BUILDINGS): err.append(f"{s}: missing a building")
        if s != "train":
            if len(d) < C.MIN_ROWS_VAL_TEST: err.append(f"{s}: too few rows")
            if d[d.regime == "crack_progression"].seq_id.nunique() < C.MIN_CRACK_SEQ_VAL_TEST: err.append(f"{s}: <{C.MIN_CRACK_SEQ_VAL_TEST} crack sequences")
            for name, cnt in (("state1", (d.state_label == 1).sum()), ("state2", (d.state_label == 2).sum()),
                              ("shock", d.shock_label.sum()), ("fault", (d.fault_type != "none").sum())):
                if cnt < C.MIN_EVENTS_PER_CLASS_VAL_TEST: err.append(f"{s}: class {name} has {cnt} rows")
    tr = df[df.split == "train"].t_c
    for s_ in ("val", "test"):
        d = df[df.split == s_].t_c
        if d.min() < tr.min() or d.max() > tr.max(): err.append(f"{s_}: temperature outside the train range (extrapolation)")
    bad = [c for c in C.MODEL_INPUT_COLUMNS if c in C.FORBIDDEN_INPUTS]
    if bad: err.append(f"forbidden columns listed as model input: {bad}")
    if C.COLUMNS[C.COLUMNS.index("rms_g"):C.COLUMNS.index("rms_g") + 4] != params_loader.FEATURE_ORDER: err.append("feature column order differs from contract (rms_g, peak_g, crest, f_hz)")
    if set(df.fault_type.unique()) - set(C.FAULT_TYPES) - {"none"}: err.append("unknown fault_type value")
    if ((df.fault_type == "none") != (df.fault_sensor == "none")).any(): err.append("fault_type inconsistent with fault_sensor")
    expected_state = np.where(df.d_true >= C.D_DANGER, 2, np.where(df.d_true >= C.D_SURVEILLANCE, 1, 0))
    if (df.state_label.to_numpy() != expected_state).any(): err.append("state_label inconsistent with d_true")
    if err: sys.exit("LEAKAGE/SPLIT CHECK FAILED:\n  - " + "\n  - ".join(err))
    print("All split and leakage checks passed.")


def summary(df):
    t = df.assign(fault=(df.fault_type != "none").astype(int)).groupby("split").agg(
        rows=("seq_id", "size"), seqs=("seq_id", "nunique"), state1=("state_label", lambda s: (s == 1).sum()),
        state2=("state_label", lambda s: (s == 2).sum()), shock=("shock_label", "sum"), fault=("fault", "sum"))
    print(t.loc[["train", "val", "test"]].to_string())
    print("t_c range per split:"); print(df.groupby("split").t_c.agg(["min", "max"]).round(1).to_string())
    print("fault types:", df[df.fault_type != "none"].fault_type.value_counts().to_dict())


def check_columns(df, v0_path):
    v0 = list(pd.read_csv(v0_path, nrows=0).columns)
    print("in v0 not in v1:", [c for c in v0 if c not in df.columns]); print("in v1 not in v0:", [c for c in df.columns if c not in v0])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=C.SEED); ap.add_argument("--features", choices=["auto", "repo", "reference"], default="auto")
    ap.add_argument("--out", default=str(CODE.parent / "04_Donnees" / "dataset_v1.csv")); ap.add_argument("--v0", default=None, help="path of dataset_v0.csv to compare columns")
    a = ap.parse_args()
    assert PARAMS["fs"] == C.FS_HZ and PARAMS["n"] == C.WINDOW, "gen_config differs from contract/params.json"
    feat = get_features(a.features, np.random.default_rng(a.seed + 1))
    df = build(a.seed, feat); run_checks(df); summary(df)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True); df.to_csv(a.out, index=False)
    print(f"written {a.out}: {len(df)} rows, {Path(a.out).stat().st_size/1e6:.2f} MB, seed {a.seed}")
    if a.v0: check_columns(df, a.v0)