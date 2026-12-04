"""Dataset generator v2. One command:  python generate_v2.py
Writes 04_Donnees/dataset_v2.csv (same 18 contract columns as v1) and 04_Donnees/dataset_v2_sequences.csv
(one row per sequence: design metadata for evaluation only, never a model input).

What changes from v1 (generate_v1.py and gen_config.py are untouched, v1 stays byte-reproducible):
  - stratified design: every fault type and every decoupled crack-gauge scenario is present in every split;
  - fault episodes do not overlap; 'crack_stuck' freezes the last valid reading;
  - crack gauge full scale 5 mm (provisional, gen_config_v2.CRACK_RANGE_MM).
Window model, temperature, shocks, features and labels are imported from generate_v1 (same physics).
"""
import argparse
import hashlib
import sys
from pathlib import Path
import numpy as np
import pandas as pd
import gen_config_v2 as C
import generate_v1 as G1          # v1 physics: make_window, temperature, f_healthy, features loader, v1 checks

SPLITS = ("train", "val", "test")
OUT_DIR = G1.CODE.parent / "04_Donnees"
SEQ_COLUMNS = ["seq_id", "bldg", "split", "regime", "variant", "dmax", "benign_mm", "n_rows",
               "ts_start_ms", "ts_end_ms", "fault_episodes"]


def schedule(rng):
    """Per building: train | gap | val | gap | test. Sequence types AND variants are fixed counts, shuffled inside each block."""
    plan, span = {}, C.TIMELINE_DAYS - 2 * C.BLOCK_GAP_DAYS
    for bname in C.BUILDINGS:
        t0, items = 0.0, []
        for split in SPLITS:
            width = span * C.BLOCK_FRACTIONS[split]
            seqs = []
            for reg, n in C.SPLIT_SEQS[split].items():
                var = [v for v, cnt in C.VARIANTS.get(reg, {}).items() for _ in range(cnt[split])]
                assert len(var) <= n, f"too many variants for {reg}/{split}"
                seqs += [(reg, v) for v in var + ["none"] * (n - len(var))]
            slot = width / len(seqs)
            for i, j in enumerate(rng.permutation(len(seqs))):
                reg, var = seqs[j]
                items.append(dict(split=split, regime=reg, variant=var,
                                  day0=t0 + (i + 0.1) * slot + rng.uniform(0, 0.3 * slot)))
            t0 += width + C.BLOCK_GAP_DAYS
        plan[bname] = items
    return plan


def fault_pools(rng, plan):
    """Balanced fault-type pool per split: every type the same number of times, dealt in random order."""
    pools = {}
    for split in SPLITS:
        n_seq = sum(1 for items in plan.values() for it in items if it["split"] == split and it["regime"] == "sensor_fault")
        n_ep, kinds = n_seq * C.FAULT_EPISODES_PER_SEQ, list(C.FAULT_TYPES)
        assert n_ep % len(kinds) == 0, f"{split}: {n_ep} episodes cannot be balanced over {len(kinds)} fault types"
        pools[split] = list(rng.permutation(kinds * (n_ep // len(kinds))))
    return pools


def episodes(rng, n, kinds):
    """Non-overlapping episodes: one per equal segment of the sequence, at least one clean row between episodes."""
    seg, out = n // len(kinds), []
    for e, k in enumerate(kinds):
        L = int(rng.integers(C.FAULT_EPISODE_LEN[0], C.FAULT_EPISODE_LEN[1] + 1))
        s0 = e * seg + 1
        start = int(rng.integers(s0, e * seg + seg - L))          # ends at least one row before the next segment
        out.append((str(k), start, start + L - 1))
    return out


def build(seed, feat):
    rng = np.random.default_rng(seed)                 # signals
    rng_design = np.random.default_rng([seed, 1])     # schedule, variants, fault pools, episode placement
    rng_aux = np.random.default_rng([seed, 2])        # humidity, variant amplitudes
    plan = schedule(rng_design)
    pools = fault_pools(rng_design, plan)
    start = pd.Timestamp(C.START_DATE, tz="UTC")
    lo, hi = C.CRACK_RANGE_MM
    rows, seqs, sid = [], [], 0
    for bname, items in plan.items():
        b = C.BUILDINGS[bname]
        for it in items:
            sid += 1
            split, reg, var, day0 = it["split"], it["regime"], it["variant"], it["day0"]
            n = C.ROWS_PER_SEQ[reg]
            off = rng.normal(0, C.T_SEQ_OFFSET_STD)
            base = max(0.05, rng.normal(C.CRACK_BASE_MEAN, C.CRACK_BASE_STD))
            dmax = rng.uniform(*C.CRACK_DMAX_RANGE) if reg == "crack_progression" else 0.0
            benign = rng_aux.uniform(*C.BENIGN_CRACK_MM) if var == "benign_crack" else 0.0
            eps = []
            if reg == "sensor_fault":
                kinds = [pools[split].pop() for _ in range(C.FAULT_EPISODES_PER_SEQ)]
                eps = episodes(rng_design, n, kinds)
            fmark = [None] * n
            for k, s, e in eps:
                for i in range(s, e + 1): fmark[i] = k
            drift, drift_step, last_good, frozen = 0.0, 0, base, None
            ts0 = ts1 = None
            for i in range(n):
                day = day0 + i * C.ROW_SPACING_MIN / 1440.0
                T = G1.temperature(rng, day, off); fh = G1.f_healthy(b, T)
                rh = round(float(np.clip(C.RH_BASE - (T - C.T_REF_C) + rng_aux.normal(0, C.RH_NOISE_STD), 0.0, 100.0)), 1)
                ramp = (i / (n - 1)) ** C.CRACK_SHAPE
                d_true = round(float(dmax * ramp), 6)
                shock = (reg == "shock" and rng.random() < C.SHOCK_ROW_PROB) or \
                        (reg == "crack_progression" and rng.random() < C.SHOCK_IN_CRACK_PROB)
                pk = rng.uniform(*(C.SHOCK_WEAK if rng.random() < C.SHOCK_WEAK_FRACTION else C.SHOCK_STRONG)) if shock else None
                x = G1.make_window(rng, fh * (1 - d_true), pk, disturbed=rng.random() < C.DISTURBANCE_PROB)
                drift += rng.normal(0, C.CRACK_DRIFT_MM)
                dmg_crack = 0.0 if var == "no_crack_gauge" else C.CRACK_PER_DAMAGE_MM * d_true
                crack = base + dmg_crack + benign * ramp + C.CRACK_THERMAL_MM_PER_C * (T - C.T_REF_C) + drift \
                        + rng.normal(0, C.CRACK_NOISE_MM)
                crack = float(np.clip(crack, lo, hi))                         # gauge saturates at its rails
                ft = fmark[i]
                if ft != "drift": drift_step = 0
                if ft != "crack_stuck": frozen = None
                if ft:
                    if ft == "stuck": x = np.full(C.WINDOW, 0.98)
                    elif ft == "dropout": x = np.zeros(C.WINDOW)
                    elif ft == "spike":
                        for j in rng.choice(C.WINDOW, int(rng.integers(1, 4)), replace=False):
                            x[j] += rng.choice([-1, 1]) * rng.uniform(*C.SPIKE_G)
                    elif ft == "drift":
                        drift_step += 1
                        crack = float(np.clip(crack + C.CRACK_FAULT_DRIFT_STEP_MM * drift_step, lo + 0.05, hi - 0.05))
                    elif ft == "crack_oor": crack = float(rng.choice([lo, hi]))
                    elif ft == "crack_stuck":
                        frozen = last_good if frozen is None else frozen      # frozen at the last valid reading
                        crack = frozen
                else:
                    last_good = crack
                f = feat(x)
                state = 2 if d_true >= C.D_DANGER else 1 if d_true >= C.D_SURVEILLANCE else 0
                ts_ms = int((start + pd.Timedelta(days=day)).timestamp() * 1000)
                ts0 = ts_ms if ts0 is None else ts0; ts1 = ts_ms
                rows.append(dict(seq_id=sid, bldg=bname, ts_ms=ts_ms, t_c=round(T, 2), rh=rh,
                                 crack_mm=round(max(crack, 0.0), 3),
                                 rms_g=f["rms_g"], peak_g=f["peak_g"], crest=f["crest"], f_hz=round(f["f_hz"], 4),
                                 f_healthy_hz=round(fh, 4), regime=reg,
                                 fault_type=ft or "none", fault_sensor=C.FAULT_TYPES[ft][0] if ft else "none",
                                 shock_label=int(shock), state_label=state, split=split, d_true=d_true))
            seqs.append(dict(seq_id=sid, bldg=bname, split=split, regime=reg, variant=var, dmax=round(dmax, 6),
                             benign_mm=round(benign, 4), n_rows=n, ts_start_ms=ts0, ts_end_ms=ts1,
                             fault_episodes=";".join(f"{k}@{s}-{e}" for k, s, e in eps)))
    assert all(len(p) == 0 for p in pools.values()), "fault pool not fully used"
    return pd.DataFrame(rows)[C.COLUMNS], pd.DataFrame(seqs)[SEQ_COLUMNS]


def run_checks_v2(df, sq):
    err = []
    lo, hi = C.CRACK_RANGE_MM
    if not df.crack_mm.between(lo, hi).all(): err.append(f"crack_mm outside the gauge range {C.CRACK_RANGE_MM}")
    if sorted(sq.seq_id) != sorted(df.seq_id.unique()): err.append("sequence file and dataset disagree on seq_id")
    m = df.groupby("seq_id")[["bldg", "split", "regime"]].first().merge(
        sq.set_index("seq_id")[["bldg", "split", "regime"]], left_index=True, right_index=True, suffixes=("", "_sq"))
    if any((m[c] != m[c + "_sq"]).any() for c in ("bldg", "split", "regime")): err.append("sequence file inconsistent with dataset")
    if (df.groupby("seq_id").size() != sq.set_index("seq_id").n_rows).any(): err.append("n_rows inconsistent")
    for s in SPLITS:
        d = df[df.split == s]; q = sq[sq.split == s]
        ep = q.fault_episodes.str.split(";").explode().dropna()
        ep = ep[ep != ""].str.split("@").str[0].value_counts()
        for k in C.FAULT_TYPES:
            rows_k = int((d.fault_type == k).sum())
            if s != "train" and rows_k < C.MIN_FAULT_ROWS_PER_TYPE_VAL_TEST: err.append(f"{s}: fault {k} has {rows_k} rows")
            if s != "train" and ep.get(k, 0) < C.MIN_FAULT_EPISODES_PER_TYPE_VAL_TEST: err.append(f"{s}: fault {k} has {ep.get(k, 0)} episodes")
        for reg, vs in C.VARIANTS.items():
            for v in vs:
                for bname in C.BUILDINGS:
                    if ((q.variant == v) & (q.bldg == bname)).sum() < 1: err.append(f"{s}/{bname}: no '{v}' sequence")
                if (q.variant == v).sum() < C.MIN_VARIANT_SEQS_PER_SPLIT: err.append(f"{s}: too few '{v}' sequences")
    ben = df[df.seq_id.isin(sq[sq.variant == "benign_crack"].seq_id)]
    if (ben.d_true != 0).any(): err.append("benign_crack sequence with damage")
    noc = sq[sq.variant == "no_crack_gauge"]
    if (noc.dmax <= 0).any() or (noc.regime != "crack_progression").any(): err.append("no_crack_gauge must be a damaged crack sequence")
    # fault episodes must match fault_type rows exactly
    for r in sq[sq.regime == "sensor_fault"].itertuples():
        f = df[df.seq_id == r.seq_id].fault_type.to_numpy()
        exp = np.array(["none"] * r.n_rows, dtype=object)
        for tok in r.fault_episodes.split(";"):
            k, se = tok.split("@"); s0, e0 = map(int, se.split("-")); exp[s0:e0 + 1] = k
        if (f != exp).any(): err.append(f"seq {r.seq_id}: fault_episodes do not match fault_type rows"); break
    if err: sys.exit("V2 CHECK FAILED:\n  - " + "\n  - ".join(err))
    print("All v2 design checks passed.")


def summary(df, sq):
    G1.summary(df)
    print("fault rows per type and split:")
    print(pd.crosstab(df.fault_type, df.split).loc[list(C.FAULT_TYPES), list(SPLITS)].to_string())
    print("variant sequences per split:")
    print(pd.crosstab(sq.variant, sq.split)[list(SPLITS)].to_string())


def md5(path):
    return hashlib.md5(Path(path).read_bytes()).hexdigest()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=C.SEED)
    ap.add_argument("--features", choices=["auto", "repo", "reference"], default="auto")
    ap.add_argument("--out", default=str(OUT_DIR / "dataset_v2.csv"))
    ap.add_argument("--seq-out", default=None, help="default: <out stem>_sequences.csv next to --out")
    a = ap.parse_args()
    assert G1.PARAMS["fs"] == C.FS_HZ and G1.PARAMS["n"] == C.WINDOW, "gen_config differs from contract/params.json"
    feat = G1.get_features(a.features, np.random.default_rng(a.seed + 1))
    df, sq = build(a.seed, feat)
    G1.run_checks(df); run_checks_v2(df, sq); summary(df, sq)
    out = Path(a.out); seq_out = Path(a.seq_out) if a.seq_out else out.with_name(out.stem + "_sequences.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False); sq.to_csv(seq_out, index=False)
    print(f"written {out}: {len(df)} rows, {out.stat().st_size / 1e6:.2f} MB, seed {a.seed}, md5 {md5(out)}")
    print(f"written {seq_out}: {len(sq)} sequences, md5 {md5(seq_out)}")
