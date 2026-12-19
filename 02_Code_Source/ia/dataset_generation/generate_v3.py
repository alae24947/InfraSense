"""Dataset generator v3 (Jalon 3 task B1). One command:  python generate_v3.py
One row = one telemetry message (4 consecutive 256-sample windows = 10.24 s), with the telemetry fields of the contract
(telemetry.schema.json) plus the v2 labels. Fixes README P12 (v1/v2: one row = one window every 600 s).

Writes, in 04_Donnees/:
  dataset_v3.csv              rows (git-ignored, regenerable: about 11 MB)
  dataset_v3_sequences.csv    one row per sequence: design metadata, evaluation only (git-ignored)
  dataset_v3_schema.json      columns, vocabularies, roles, observed ranges (committed; checked by run_data_tests.py)
Contract v3 (decision 14 Dec 2026): f_hz = mean of the 4 window spectra (features.py telemetry_features, the code the
Python Edge emulator uses and the firmware mirrors), flags = OR over the 4 windows.
Options:
  --spectra last   f_hz of the last window only (contract v2), for comparison; file dataset_v3_last.csv
  --alpha-pos      frequency RISES with temperature (README P23 sensitivity test); file dataset_v3_alpha_pos.csv
Unchanged from v2 (imported): sequence schedule, stratified fault pool, variants, gauge model, labels, seed.
Unchanged from v1 (imported): damped-oscillator window model, temperature, shocks, features (shared features.py).
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
import numpy as np
import pandas as pd
import gen_config_v3 as C
import generate_v1 as G1          # window physics, temperature, f_healthy, features loader (puts data_preprocessing on path)
import generate_v2 as G2          # schedule, balanced fault pool, non-overlapping episodes, v2 design checks
import features as SF             # shared feature code (contract v3 telemetry_features)
import features_reference as FR   # independent implementation, parity check at start

SPLITS = G2.SPLITS
OUT_DIR = G2.OUT_DIR
SEQ_COLUMNS = G2.SEQ_COLUMNS
SCRIPTS = G1.CODE / "scripts"
CONFIG_H = G1.CODE / "edge" / "config.h"
START_MS = int(pd.Timestamp(C.START_DATE, tz="UTC").timestamp() * 1000)


# ---------------------------------------------------------------- contract and firmware cross-checks
def check_contract():
    p = G1.PARAMS
    assert p["fs"] == C.FS_HZ and p["n"] == C.WINDOW, "gen_config differs from contract/params.json"
    assert int(p["raw"]["telemetry_every_n_windows"]) == C.TELEMETRY_EVERY_N_WINDOWS, "telemetry_every_n_windows differs from params.json"
    h = CONFIG_H.read_text(encoding="utf-8")
    def define(name):
        m = re.search(rf"#define\s+{name}\s+([0-9.]+)f?", h)
        assert m, f"edge/config.h: {name} not found"
        return float(m.group(1))
    for name, mine in (("TELEMETRY_EVERY_N_WINDOWS", C.TELEMETRY_EVERY_N_WINDOWS), ("SHOCK_G_DEFAULT", C.SHOCK_G_RULE),
                       ("CRACK_RAIL_ADC", C.CRACK_RAIL_ADC), ("CRACK_RANGE_MM", C.CRACK_RANGE_MM[1])):
        assert define(name) == mine, f"gen_config_v3 {name} = {mine} differs from edge/config.h ({define(name)})"


# ---------------------------------------------------------------- signal of one telemetry
def make_stream(rng, f, shock_peak=None, disturbed=False):
    """4 consecutive windows of one continuous oscillation (v1 window model). A shock goes into the LAST window."""
    n = C.WINDOW * C.TELEMETRY_EVERY_N_WINDOWS
    a = C.SIGNAL_RMS_G * np.exp(rng.normal(0, C.SIGNAL_RMS_LOGSTD))
    x = a * G1.resonator(rng, f, n=n)
    x = x + rng.normal(0, C.MPU_NOISE_RMS_G * (C.DISTURBANCE_GAIN if disturbed else 1.0), n)
    if shock_peak:
        n0 = n - C.WINDOW + int(rng.integers(20, 180)); t = np.arange(n - n0) / C.FS_HZ
        s = np.exp(-t / C.SHOCK_TAU_S) * np.sin(2 * np.pi * f * t + rng.uniform(0, 6.28))
        x[n0:] += shock_peak * s * rng.choice([-1, 1])
    return x


def check_telemetry_parity(rng):
    """features.py telemetry_features vs the independent features_reference.telemetry_features (contract v3)."""
    n = C.WINDOW * C.TELEMETRY_EVERY_N_WINDOWS
    for i in range(25):
        x = rng.normal(0, 0.005, n) + 0.004 * np.sin(2 * np.pi * rng.uniform(2, 15) * np.arange(n) / C.FS_HZ)
        if i % 5 == 0: x[:C.WINDOW] = 0.98                                   # a degenerate window is excluded
        a, b = SF.telemetry_features(x), FR.telemetry_features(x)
        assert abs(a["f_hz"] - b["f_hz"]) <= G1.PARAMS["tol_f_hz"], f"telemetry f_hz parity: {a} vs {b}"


# ---------------------------------------------------------------- device flags (firmware.ino / edge_logic.h rules)
def crack_at_rail(mm):
    raw = int(round(mm / C.CRACK_RANGE_MM[1] * C.ADC_MAX))
    return raw <= C.CRACK_RAIL_ADC or raw >= C.ADC_MAX - C.CRACK_RAIL_ADC


<<<<<<< HEAD
def device_flags(fault_type, crack_mm, peak_max_g):
    """Telemetry flags = OR over its windows (contract v3): peak_max_g = largest window peak_g of the telemetry."""
    fl = C.FLAG_MPU_ERR if fault_type == "dropout" else 0
    if crack_at_rail(crack_mm): fl |= C.FLAG_CRACK_ERR
    if not fl & C.FLAG_MPU_ERR and peak_max_g >= C.SHOCK_G_RULE: fl |= C.FLAG_SHOCK
    return fl


# ---------------------------------------------------------------- dataset
def build(seed, feat, spectra=C.SPECTRA_DEFAULT, alpha_pos=False):
    """Returns (rows, sequences, peak_max): peak_max = largest window peak of each telemetry (flag check only)."""
=======
def device_flags(fault_type, crack_mm, peak_max_g, peak_oor=False):
    """Telemetry flags = OR over its windows (contract v3): peak_max_g = largest window peak_g of the telemetry.
    peak_oor: B3/P6 bit7, f_hz = 0 on a non-degenerate window/telemetry (dominant peak outside [1,20] Hz)."""
    fl = C.FLAG_MPU_ERR if fault_type == "dropout" else 0
    if crack_at_rail(crack_mm): fl |= C.FLAG_CRACK_ERR
    if not fl & C.FLAG_MPU_ERR and peak_max_g >= C.SHOCK_G_RULE: fl |= C.FLAG_SHOCK
    if peak_oor: fl |= C.FLAG_PEAK_OOR
    return fl


def peak_oor_of_telemetry(feat, x, W, NW, f_hz, last_crest):
    """Firmware rule (B3/P6): bit7 if any non-degenerate window has f_hz = 0 (peak outside band), or if the
    telemetry's (averaged) f_hz is 0 while the last window is not degenerate."""
    if f_hz == 0 and last_crest != 0:
        return True
    for j in range(NW):
        fj = feat(x[j * W:(j + 1) * W])
        if fj["crest"] != 0 and fj["f_hz"] == 0:
            return True
    return False


# ---------------------------------------------------------------- dataset
def build(seed, feat, spectra=C.SPECTRA_DEFAULT, alpha_pos=False):
    """Returns (rows, sequences, peak_max, peak_oor): peak_max = largest window peak of each telemetry (flag
    check only), peak_oor = bit7 flag source (B3/P6)."""
>>>>>>> origin/main
    buildings = C.ALPHA_POS_BUILDINGS if alpha_pos else C.BUILDINGS
    rng = np.random.default_rng(seed)                 # signals
    rng_design = np.random.default_rng([seed, 1])     # schedule, variants, fault pools, episode placement
    rng_aux = np.random.default_rng([seed, 2])        # humidity, variant amplitudes
    plan = G2.schedule(rng_design)
    pools = G2.fault_pools(rng_design, plan)
    lo, hi = C.CRACK_RANGE_MM
    W, NW = C.WINDOW, C.TELEMETRY_EVERY_N_WINDOWS
<<<<<<< HEAD
    rows, seqs, peak_max, sid = [], [], [], 0
=======
    rows, seqs, peak_max, peak_oor, sid = [], [], [], [], 0
>>>>>>> origin/main
    for bname, items in plan.items():
        b = buildings[bname]
        for it in items:
            sid += 1
            split, reg, var = it["split"], it["regime"], it["variant"]
            n = C.ROWS_PER_SEQ[reg]
            seq0 = int(round(it["day0"] * 86_400_000)) // C.ROW_MS       # telemetry counter of the first row
            off = rng.normal(0, C.T_SEQ_OFFSET_STD)
            base = max(0.05, rng.normal(C.CRACK_BASE_MEAN, C.CRACK_BASE_STD))
            dmax = rng.uniform(*C.CRACK_DMAX_RANGE) if reg == "crack_progression" else 0.0
            benign = rng_aux.uniform(*C.BENIGN_CRACK_MM) if var == "benign_crack" else 0.0
            eps = []
            if reg == "sensor_fault":
                eps = G2.episodes(rng_design, n, [pools[split].pop() for _ in range(C.FAULT_EPISODES_PER_SEQ)])
            fmark = [None] * n
            for k, s, e in eps:
                for i in range(s, e + 1): fmark[i] = k
            drift, drift_step, last_good, frozen = 0.0, 0, base, None
            for i in range(n):
                seq = seq0 + i
                rel_ms = seq * C.ROW_MS
                day = rel_ms / 86_400_000
                T = G1.temperature(rng, day, off); fh = G1.f_healthy(b, T)
                rh = round(float(np.clip(C.RH_BASE - (T - C.T_REF_C) + rng_aux.normal(0, C.RH_NOISE_STD), 0.0, 100.0)), 1)
                ramp = (i / (n - 1)) ** C.CRACK_SHAPE
                d_true = round(float(dmax * ramp), 6)
                shock = (reg == "shock" and rng.random() < C.SHOCK_ROW_PROB) or \
                        (reg == "crack_progression" and rng.random() < C.SHOCK_IN_CRACK_PROB)
                pk = rng.uniform(*(C.SHOCK_WEAK if rng.random() < C.SHOCK_WEAK_FRACTION else C.SHOCK_STRONG)) if shock else None
                x = make_stream(rng, fh * (1 - d_true), pk, disturbed=rng.random() < C.DISTURBANCE_PROB)
                drift += rng.normal(0, C.CRACK_DRIFT_MM)
                dmg_crack = 0.0 if var == "no_crack_gauge" else C.CRACK_PER_DAMAGE_MM * d_true
                crack = base + dmg_crack + benign * ramp + C.CRACK_THERMAL_MM_PER_C * (T - C.T_REF_C) + drift \
                        + rng.normal(0, C.CRACK_NOISE_MM)
                crack = float(np.clip(crack, lo, hi))
                ft = fmark[i]
                if ft != "drift": drift_step = 0
                if ft != "crack_stuck": frozen = None
                if ft:
                    if ft == "stuck": x = np.full(W * NW, 0.98)
                    elif ft == "dropout": x = np.zeros(W * NW)
                    elif ft == "spike":                                   # in the last window, like a shock
                        for j in rng.choice(W, int(rng.integers(1, 4)), replace=False):
                            x[W * (NW - 1) + j] += rng.choice([-1, 1]) * rng.uniform(*C.SPIKE_G)
                    elif ft == "drift":
                        drift_step += 1
                        crack = float(np.clip(crack + C.CRACK_FAULT_DRIFT_STEP_MM * drift_step, lo + 0.05, hi - 0.05))
                    elif ft == "crack_oor": crack = float(rng.choice([lo, hi]))
                    elif ft == "crack_stuck":
                        frozen = last_good if frozen is None else frozen
                        crack = frozen
                else:
                    last_good = crack
                f = feat(x[W * (NW - 1):])                                  # rms/peak/crest: last window
                f_hz = SF.telemetry_features(x)["f_hz"] if spectra == "avg4" else f["f_hz"]   # v3: mean spectrum
                pk_max = max(float(np.max(np.abs(w - w.mean()))) for w in x.reshape(NW, W))
                peak_max.append(pk_max)
<<<<<<< HEAD
                crack_mm = round(max(crack, 0.0), 3)
                rows.append(dict(seq_id=sid, bldg=bname, seq=seq, ts_ms=START_MS + rel_ms, t_c=round(T, 2), rh=rh,
                                 crack_mm=crack_mm, rms_g=f["rms_g"], peak_g=f["peak_g"], crest=f["crest"],
                                 f_hz=round(f_hz, 4), flags=device_flags(ft or "none", crack_mm, pk_max),
=======
                oor = peak_oor_of_telemetry(feat, x, W, NW, f_hz, f["crest"])
                peak_oor.append(oor)
                crack_mm = round(max(crack, 0.0), 3)
                rows.append(dict(seq_id=sid, bldg=bname, seq=seq, ts_ms=START_MS + rel_ms, t_c=round(T, 2), rh=rh,
                                 crack_mm=crack_mm, rms_g=f["rms_g"], peak_g=f["peak_g"], crest=f["crest"],
                                 f_hz=round(f_hz, 4), flags=device_flags(ft or "none", crack_mm, pk_max, oor),
>>>>>>> origin/main
                                 f_healthy_hz=round(fh, 4), regime=reg,
                                 fault_type=ft or "none", fault_sensor=C.FAULT_TYPES[ft][0] if ft else "none",
                                 shock_label=int(shock), state_label=2 if d_true >= C.D_DANGER else 1 if d_true >= C.D_SURVEILLANCE else 0,
                                 split=split, d_true=d_true))
            seqs.append(dict(seq_id=sid, bldg=bname, split=split, regime=reg, variant=var, dmax=round(dmax, 6),
                             benign_mm=round(benign, 4), n_rows=n, ts_start_ms=START_MS + seq0 * C.ROW_MS,
                             ts_end_ms=START_MS + (seq0 + n - 1) * C.ROW_MS,
                             fault_episodes=";".join(f"{k}@{s}-{e}" for k, s, e in eps)))
    assert all(len(p) == 0 for p in pools.values()), "fault pool not fully used"
<<<<<<< HEAD
    return pd.DataFrame(rows)[C.COLUMNS], pd.DataFrame(seqs)[SEQ_COLUMNS], np.array(peak_max)
=======
    return pd.DataFrame(rows)[C.COLUMNS], pd.DataFrame(seqs)[SEQ_COLUMNS], np.array(peak_max), np.array(peak_oor)
>>>>>>> origin/main


# ---------------------------------------------------------------- checks
def to_telemetry(r, node="node1", fw="edge-0.1.0"):
    """A dataset row as the contract telemetry message the Edge would publish (n_win 4, overflow 0, no sim block)."""
    m = {"schema": 1, "node": node, "bldg": r["bldg"], "seq": int(r["seq"]), "ts_ms": int(r["ts_ms"]), "fw": fw}
    for k in ("rms_g", "peak_g", "crest", "f_hz", "t_c", "rh", "crack_mm"): m[k] = float(r[k])
    m.update(flags=int(r["flags"]), n_win=C.TELEMETRY_EVERY_N_WINDOWS, overflow=0)
    return m


<<<<<<< HEAD
def run_checks_v3(df, sq, peak_max):
=======
def run_checks_v3(df, sq, peak_max, peak_oor):
>>>>>>> origin/main
    err = []
    if list(df.columns) != C.CONTRACT_COLUMNS: err.append(f"columns {list(df.columns)} != {C.CONTRACT_COLUMNS}")
    if (df.groupby("seq_id").split.nunique() > 1).any(): err.append("a seq_id appears in two splits")
    for bname, d in df.groupby("bldg"):
        if not d.ts_ms.is_monotonic_increasing or d.seq.duplicated().any(): err.append(f"{bname}: telemetry times not increasing")
        r = d.groupby("split").ts_ms.agg(["min", "max"])
        for a, b in (("train", "val"), ("val", "test")):
            gap = (r.loc[b, "min"] - r.loc[a, "max"]) / 86_400_000
            if gap < C.MIN_GAP_DAYS: err.append(f"{bname}: gap {a}->{b} = {gap:.2f} d < {C.MIN_GAP_DAYS}")
    if ((df.ts_ms - START_MS) != df.seq * C.ROW_MS).any(): err.append("ts_ms is not START + seq * 10240 ms")
    g = df.groupby("seq_id")
    if (g.ts_ms.diff().dropna() != C.ROW_MS).any(): err.append("rows of a sequence are not 10 240 ms apart")
    for s in SPLITS:
        d = df[df.split == s]
        if set(d.bldg) != set(C.BUILDINGS): err.append(f"{s}: missing a building")
        if len(d) < C.MIN_ROWS_PER_SPLIT: err.append(f"{s}: {len(d)} rows < {C.MIN_ROWS_PER_SPLIT}")
        if s != "train":
            if d[d.regime == "crack_progression"].seq_id.nunique() < C.MIN_CRACK_SEQ_VAL_TEST: err.append(f"{s}: too few crack sequences")
            for name, cnt in (("state1", (d.state_label == 1).sum()), ("state2", (d.state_label == 2).sum()),
                              ("shock", d.shock_label.sum()), ("fault", (d.fault_type != "none").sum())):
                if cnt < C.MIN_EVENTS_PER_CLASS_VAL_TEST: err.append(f"{s}: class {name} has {cnt} rows")
    tr, tol = df[df.split == "train"].t_c, C.T_EXTRAPOLATION_TOL_C
    for s in ("val", "test"):
        d = df[df.split == s].t_c
        out = int(((d < tr.min()) | (d > tr.max())).sum())
        if d.min() < tr.min() - tol or d.max() > tr.max() + tol:
            err.append(f"{s}: temperature more than {tol} degC outside the train range (extrapolation)")
        elif out:
            print(f"note: {s}: {out} rows outside the train temperature range [{tr.min()}, {tr.max()}] by at most "
                  f"{max(tr.min() - d.min(), d.max() - tr.max(), 0):.2f} degC (tolerance {tol} degC)")
    bad = [c for c in C.MODEL_INPUT_COLUMNS if c in C.FORBIDDEN_INPUTS]
    if bad: err.append(f"forbidden columns listed as model input: {bad}")
    i = C.COLUMNS.index("rms_g")
    if C.COLUMNS[i:i + 4] != G1.params_loader.FEATURE_ORDER: err.append("feature column order differs from the contract")
    if set(df.fault_type.unique()) - set(C.FAULT_TYPES) - {"none"}: err.append("unknown fault_type value")
    if ((df.fault_type == "none") != (df.fault_sensor == "none")).any(): err.append("fault_type inconsistent with fault_sensor")
    exp = np.where(df.d_true >= C.D_DANGER, 2, np.where(df.d_true >= C.D_SURVEILLANCE, 1, 0))
    if (df.state_label.to_numpy() != exp).any(): err.append("state_label inconsistent with d_true")
<<<<<<< HEAD
    recomputed = [device_flags(ft, c, p) for ft, c, p in zip(df.fault_type, df.crack_mm, peak_max)]
    if (df["flags"].to_numpy() != np.array(recomputed)).any(): err.append("flags differ from the firmware rules")
    if (df["flags"] & ~(C.FLAG_MPU_ERR | C.FLAG_CRACK_ERR | C.FLAG_SHOCK)).any(): err.append("unexpected flag bit")
=======
    recomputed = [device_flags(ft, c, p, o) for ft, c, p, o in zip(df.fault_type, df.crack_mm, peak_max, peak_oor)]
    if (df["flags"].to_numpy() != np.array(recomputed)).any(): err.append("flags differ from the firmware rules")
    if (df["flags"] & ~(C.FLAG_MPU_ERR | C.FLAG_CRACK_ERR | C.FLAG_SHOCK | C.FLAG_PEAK_OOR)).any(): err.append("unexpected flag bit")
>>>>>>> origin/main
    deg = df.rms_g < G1.PARAMS["min_rms"]
    if (df.crest[deg] != 0).any() or (df.f_hz[deg] != 0).any(): err.append("degenerate window without crest = f_hz = 0")
    # every row must be a valid contract telemetry message: all flagged/fault/shock rows + every 10th row
    sys.path.insert(0, str(SCRIPTS))
    import validate_contract as vc
    pick = df[(df["flags"] != 0) | (df.fault_type != "none") | (df.shock_label == 1) | (df.index % 10 == 0)]
    nbad = 0
    for r in pick.to_dict("records"):
        e = vc.validate("telemetry", to_telemetry(r), r["bldg"])
        if e:
            nbad += 1
            if nbad <= 3: err.append(f"row seq_id {r['seq_id']} seq {r['seq']} is not a valid telemetry: {e[0]}")
    if nbad: err.append(f"{nbad} of {len(pick)} checked rows are not valid telemetry messages")
    if err: sys.exit("V3 CHECK FAILED:\n  - " + "\n  - ".join(err))
    print(f"All v3 checks passed ({len(pick)} rows validated as contract telemetry messages).")


# ---------------------------------------------------------------- schema (vocabularies from the config, ranges measured)
COLUMN_DOC = {
    "seq_id": ("int", None, "id", "sequence id; a sequence is never split across train/val/test"),
    "bldg": ("str", None, "id", "simulated building (telemetry field bldg)"),
    "seq": ("int", None, "id", "telemetry counter of the node since the start of the timeline (telemetry field seq); +1 per 10.24 s, gaps between sequences"),
    "ts_ms": ("int", "ms since Unix epoch, UTC", "time", "telemetry timestamp = 2026-01-01 + seq * 10 240 ms (telemetry field ts_ms)"),
    "t_c": ("float", "degC", "model input", "air/wall temperature [A] seasonal + daily + offset + noise"),
    "rh": ("float", "%", "forbidden input", "relative humidity, 55 - (t_c - 20) + noise [A]; not a model input"),
    "crack_mm": ("float", "mm", "model input", "crack gauge reading = base + 5*d + thermal + drift + noise [A], clipped to the gauge range 0-5 mm [A provisional]"),
    "rms_g": ("float", "g", "model input (edge feature 1)", "rms of the mean-removed LAST window of the telemetry"),
    "peak_g": ("float", "g", "model input (edge feature 2)", "max |x| of the mean-removed last window"),
    "crest": ("float", "1", "model input (edge feature 3)", "peak_g / rms_g; 0 if rms_g < 1e-6"),
<<<<<<< HEAD
    "f_hz": ("float", "Hz", "model input (edge feature 4)", "dominant frequency, Hann + log-parabola on bins 3..51 of the MEAN magnitude spectrum of the 4 windows (contract v3); 0 if the last window has rms_g < 1e-6. dataset_v3_last.csv: last window only (contract v2)"),
    "flags": ("int", None, "gate (device field, not a default input)", "telemetry flags as the firmware sets them, OR over the 4 windows: bit0 MPU error (dropout), bit2 crack gauge at a rail, bit4 a window with peak_g >= 0.05 g without MPU error"),
=======
    "f_hz": ("float", "Hz", "model input (edge feature 4)", "dominant frequency, Hann + log-parabola on bins 3..51 of the MEAN magnitude spectrum of the 4 windows (contract v3); 0 if the last window has rms_g < 1e-6 or if the dominant peak of the spectrum is outside 1-20 Hz (flag bit7, B3/P6). dataset_v3_last.csv: last window only (contract v2)"),
    "flags": ("int", None, "gate (device field, not a default input)", "telemetry flags as the firmware sets them, OR over the 4 windows: bit0 MPU error (dropout), bit2 crack gauge at a rail, bit4 a window with peak_g >= 0.05 g without MPU error, bit7 frequency peak outside [1,20] Hz in a window (f_hz = 0 if the telemetry peak is out of band)"),
>>>>>>> origin/main
    "f_healthy_hz": ("float", "Hz", "forbidden input (answer key)", "noise-free healthy frequency at t_c; evaluation only"),
    "regime": ("str", None, "label (sequence type)", "scenario of the whole sequence, not a row label; variants are in dataset_v3_sequences.csv"),
    "fault_type": ("str", None, "label", "injected sensor fault in this telemetry; none outside fault episodes"),
    "fault_sensor": ("str", None, "label", "sensor affected by fault_type; none iff fault_type is none"),
    "shock_label": ("int", None, "label", "1 iff a shock was injected in the last window of this telemetry"),
    "state_label": ("int", None, "label", "structural truth from d_true: 0 Normal, 1 Surveillance (d >= 0.02), 2 Danger (d >= 0.06) [A]"),
    "split": ("str", None, "split", "chronological block per building: train | 3 d gap | val | 3 d gap | test"),
    "d_true": ("float", "1 (fraction)", "forbidden input (answer key)", "noise-free damage fraction 1 - f_damaged / f_healthy(T)"),
}
VALUES = {"bldg": list(C.BUILDINGS), "regime": ["healthy", "shock", "sensor_fault", "crack_progression"],
          "fault_type": ["none"] + list(C.FAULT_TYPES), "fault_sensor": ["none", "mpu6050", "crack"],
          "shock_label": [0, 1], "state_label": [0, 1, 2], "split": list(SPLITS)}


def schema(df):
    cols = []
    for name in C.COLUMNS:
        typ, unit, role, desc = COLUMN_DOC[name]
        c = {"name": name, "type": typ, "unit": unit}
        if name in VALUES: c["values"] = VALUES[name]
        elif typ in ("int", "float") and name not in ("ts_ms",):
            c["observed_range"] = [round(float(df[name].min()), 6), round(float(df[name].max()), 6)]
        if name == "crack_mm": c["valid_range"] = list(C.CRACK_RANGE_MM)
        if name == "flags": c["valid_range"] = [0, 255]
        c.update(role=role, description=desc)
        cols.append(c)
    return {
        "dataset": "dataset_v3.csv",
        "generator": f"02_Code_Source/ia/dataset_generation/generate_v3.py + gen_config_v3.py (seed {C.SEED})",
        "status": "Jalon 3 task B1. Columns = telemetry message fields + v2 labels. Contract v3 (decision 14 Dec 2026): f_hz "
                  "from the mean of the 4 window spectra, flags = OR over the windows. "
                  "Vocabularies kept from v0/v1/v2 (DD-2). Crack gauge range 0-5 mm is PROVISIONAL [A].",
        "row": "one telemetry = 4 consecutive 256-sample windows (10.24 s at 100 Hz); rows of a sequence are 10 240 ms apart",
        "variants": {"dataset_v3_last.csv": "same draws, f_hz of the last window only (contract v2), for comparison",
                     "dataset_v3_alpha_pos.csv": "same draws, temperature slopes +0.10 / +0.12 %/degC (README P23)"},
        "telemetry_constants": {"schema": 1, "node": "node1", "n_win": C.TELEMETRY_EVERY_N_WINDOWS, "overflow": 0, "sim": "absent (flag bit 5 not set)"},
        "observed_ranges": "measured on dataset_v3.csv seed 2027 (synthetic), not physical limits",
        "columns": cols,
        "model_inputs_default": list(C.MODEL_INPUT_COLUMNS),
        "forbidden_inputs": list(C.FORBIDDEN_INPUTS),
        "companion_file": {"name": "dataset_v3_sequences.csv", "role": "evaluation only, never a model input",
                           "columns": "same as dataset_v2_sequences.csv; fault_episodes are row indexes inside the sequence"},
    }


def out_name(spectra, alpha_pos):
    return "dataset_v3" + ("" if spectra == C.SPECTRA_DEFAULT else f"_{spectra}") + ("_alpha_pos" if alpha_pos else "") + ".csv"


def md5(path):
    return hashlib.md5(Path(path).read_bytes()).hexdigest()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=C.SEED)
    ap.add_argument("--features", choices=["auto", "repo", "reference"], default="auto")
    ap.add_argument("--spectra", choices=C.SPECTRA_MODES, default=C.SPECTRA_DEFAULT)
    ap.add_argument("--alpha-pos", action="store_true", help="temperature slopes > 0 (README P23)")
    ap.add_argument("--out", default=None, help="default: 04_Donnees/dataset_v3[_last][_alpha_pos].csv")
    a = ap.parse_args()
    check_contract()
    feat = G1.get_features(a.features, np.random.default_rng(a.seed + 1))
    check_telemetry_parity(np.random.default_rng(a.seed + 2))
<<<<<<< HEAD
    df, sq, peak_max = build(a.seed, feat, a.spectra, a.alpha_pos)
    run_checks_v3(df, sq, peak_max); G2.run_checks_v2(df, sq); G2.summary(df, sq)
=======
    df, sq, peak_max, peak_oor = build(a.seed, feat, a.spectra, a.alpha_pos)
    run_checks_v3(df, sq, peak_max, peak_oor); G2.run_checks_v2(df, sq); G2.summary(df, sq)
>>>>>>> origin/main
    out = Path(a.out) if a.out else OUT_DIR / out_name(a.spectra, a.alpha_pos)
    seq_out = out.with_name(out.stem + "_sequences.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False); sq.to_csv(seq_out, index=False)
    print(f"written {out}: {len(df)} rows, {out.stat().st_size / 1e6:.2f} MB, seed {a.seed}, spectra {a.spectra}, "
          f"alpha {'> 0' if a.alpha_pos else '< 0'}, md5 {md5(out)}")
    print(f"written {seq_out}: {len(sq)} sequences, md5 {md5(seq_out)}")
    if a.spectra == C.SPECTRA_DEFAULT and not a.alpha_pos:           # the canonical file owns the schema
        sch = out.with_name(out.stem + "_schema.json")
        sch.write_text(json.dumps(schema(df), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"written {sch}")
