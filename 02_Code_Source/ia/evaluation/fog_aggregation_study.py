"""Fog aggregation study (decision D4): which aggregation of single-window f_hz should the Fog use?
Data-side study by the data role (not the modelling role's model). Frequency path only (no crack_mm), protocol (a) of label_rule.md.

Method (fixed BEFORE looking at results):
  1. Temperature compensation per building: f_exp(T) = a + b*T fitted on TRAIN rows only
     (state 0, not flagged, f_hz > 0), one 3-MAD outlier rejection pass. f_healthy_hz is never used.
  2. Damage estimate per window: d_hat = 1 - f_hz / f_exp(T).
  3. Valid rows = not flagged (no fault, no shock). Aggregation is causal, inside one sequence, over the
     last K valid rows. Decision: 2 if agg >= 0.06, 1 if agg >= 0.02, else 0 (the label thresholds, not tuned).
  4. Scoring set: valid rows with at least KMAX = 24 valid rows before them in their sequence, the SAME rows for
     every strategy (a window larger than the history would otherwise be scored on different rows).
  5. Selection on VALIDATION: highest macro-F1 among strategies with row false-alarm rate (H1) <= 5 %;
     ties -> smaller K (shorter delay). The selected strategy is then reported ONCE on TEST.
Run:  python fog_aggregation_study.py [--version v2]   -> prints tables, writes the results markdown.
"""
import argparse
import sys
from pathlib import Path
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "data_preprocessing"))
import dataset_io as dio

D1, D2 = dio.D_SURVEILLANCE, dio.D_DANGER
KS = (3, 6, 12, 18, 24)
KMAX = max(KS)
ROW_MIN = 10                      # minutes between rows; main() sets it from ts_ms (v1/v2: 10, v3: 10.24 s = 0.170667)
H1_MAX = 0.05


def compensation(train):
    fit = {}
    for b, g in train.groupby("bldg"):
        g = g[(g.state_label == 0) & ~g.is_flagged & (g.f_hz > 0)]
        coef = np.polyfit(g.t_c, g.f_hz, 1)
        r = g.f_hz - np.polyval(coef, g.t_c); mad = np.median(np.abs(r - np.median(r)))
        keep = np.abs(r - np.median(r)) <= 3 * 1.4826 * mad
        fit[b] = np.polyfit(g.t_c[keep], g.f_hz[keep], 1)
    return fit


def aggregate(v, kind, K):
    s = pd.Series(v)
    if kind == "single": return v
    if kind == "mean": return s.rolling(K, min_periods=1).mean().to_numpy()
    if kind == "median": return s.rolling(K, min_periods=1).median().to_numpy()
    if kind == "trimmed":           # 20 % trimmed mean
        return s.rolling(K, min_periods=1).apply(lambda w: np.mean(np.sort(w)[int(.2 * len(w)):len(w) - int(.2 * len(w)) or None]), raw=True).to_numpy()
    if kind == "ewma": return s.ewm(span=K, adjust=False).mean().to_numpy()
    raise ValueError(kind)


def to_state(a): return np.where(a >= D2, 2, np.where(a >= D1, 1, 0))


def confirm(pred, n=2):
    """Hysteresis: the output changes only after the same new state is proposed n times in a row."""
    out, cur, cand, cnt = np.empty_like(pred), 0, 0, 0
    for i, p in enumerate(pred):
        if p == cur: cand, cnt = cur, 0
        elif p == cand: cnt += 1
        else: cand, cnt = p, 1
        if cand != cur and cnt >= n: cur = cand
        out[i] = cur
    return out


STRATEGIES = [("single", 1, False)] + [(k, K, c) for K in KS for k, c in
              (("mean", False), ("median", False), ("trimmed", False), ("ewma", False), ("median", True))]


def name(kind, K, c): return "single window" if kind == "single" else f"{kind} K={K}" + (" +confirm2" if c else "")


def predict(df, fit):
    """Returns {strategy: DataFrame(seq_id, idx, state, pred)} on valid rows only, with history length."""
    res = {s: [] for s in STRATEGIES}
    for sid, g in df[~df.is_flagged].groupby("seq_id", sort=False):
        b = g.bldg.iloc[0]
        dh = (1 - g.f_hz / np.polyval(fit[b], g.t_c)).to_numpy()
        base = dict(seq_id=sid, regime=g.regime.iloc[0], pos=np.arange(len(g)), idx=g["row_in_seq"].to_numpy(), state=g.state_label.to_numpy())
        for s in STRATEGIES:
            kind, K, c = s
            p = to_state(aggregate(dh, kind, K))
            res[s].append(pd.DataFrame({**base, "pred": confirm(p) if c else p}))
    return {s: pd.concat(v, ignore_index=True) for s, v in res.items()}


def macro_f1(y, p):
    f = []
    for k in (0, 1, 2):
        tp = ((p == k) & (y == k)).sum(); fp = ((p == k) & (y != k)).sum(); fn = ((p != k) & (y == k)).sum()
        f.append(2 * tp / (2 * tp + fp + fn) if tp + fp + fn else 1.0)
    return float(np.mean(f))


def score(r):
    sc = r[r.pos >= KMAX - 1]                                        # common scoring set
    y, p = sc.state.to_numpy(), sc.pred.to_numpy()
    h1 = float((p[y == 0] > 0).mean())
    seq_fa = float(sc[sc.regime != "crack_progression"].groupby("seq_id").pred.max().gt(0).mean())
    rec = float((p[y > 0] > 0).mean()); rec2 = float((p[y == 2] == 2).mean())
    delays, delays2, missed = [], [], 0
    for sid, g in r[r.regime == "crack_progression"].groupby("seq_id"):       # delay on all valid rows of crack sequences
        t1 = g.idx[g.state >= 1].min(); a1 = g.idx[(g.pred >= 1) & (g.idx >= t1)].min() if (g.state >= 1).any() else np.nan
        if np.isnan(a1): missed += 1
        else: delays.append((a1 - t1) * ROW_MIN)
        if (g.state == 2).any():
            t2 = g.idx[g.state == 2].min(); a2 = g.idx[(g.pred == 2) & (g.idx >= t2)].min()
            if not np.isnan(a2): delays2.append((a2 - t2) * ROW_MIN)
    return dict(macro_f1=macro_f1(y, p), H1=h1, seq_FA=seq_fa, recall_dmg=rec, recall_danger=rec2,
                delay_S_min=float(np.median(delays)) if delays else np.nan,
                delay_D_min=float(np.median(delays2)) if delays2 else np.nan, missed_seqs=missed, n_rows=len(sc))


def table(df, fit):
    pr = predict(df, fit)
    t = pd.DataFrame({name(*s): score(r) for s, r in pr.items()}).T
    t.index.name = "strategy"; return t


def fmt(t):
    t = t.copy()
    for c in ("macro_f1", "H1", "seq_FA", "recall_dmg", "recall_danger"): t[c] = (100 * t[c]).round(1) if c != "macro_f1" else t[c].round(3)
    for c in ("delay_S_min", "delay_D_min"): t[c] = t[c].round(0 if ROW_MIN >= 1 else 1)   # v3 delays are ~1-2 min
    return t.rename(columns={"H1": "H1 %", "seq_FA": "seq FA %", "recall_dmg": "recall S+ %", "recall_danger": "recall D %",
                             "delay_S_min": "delay S (min)", "delay_D_min": "delay D (min)"})


def md(t):
    """Markdown table without the optional 'tabulate' dependency."""
    cols = [t.index.name or ""] + list(t.columns)
    rows = [[str(i)] + ["" if pd.isna(v) else (f"{v:g}" if isinstance(v, (float, np.floating)) else str(v)) for v in r]
            for i, r in zip(t.index, t.to_numpy())]
    return "\n".join(["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)] + ["| " + " | ".join(r) + " |" for r in rows])


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--version", default="v2")
    ap.add_argument("--out", default=None); a = ap.parse_args()
    df = dio.add_flags(dio.load(a.version))
    df["row_in_seq"] = df.groupby("seq_id").cumcount()
    global ROW_MIN
    step = float(df.groupby("seq_id").ts_ms.diff().median()) / 60000
    ROW_MIN = int(step) if step == int(step) else step
    fit = compensation(df[df.split == "train"])
    val = table(df[df.split == "val"], fit)
    ok = val[val.H1 <= H1_MAX]
    best = ok.sort_values("macro_f1", ascending=False, kind="stable").index[0] if len(ok) else None
    test = table(df[df.split == "test"], fit)
    lines = [f"# Fog aggregation study, dataset {a.version} (generated by `02_Code_Source/ia/evaluation/fog_aggregation_study.py`)", "",
             "Do not edit by hand: re-run the script. [M-syn] synthetic data. Frequency path only, protocol (a) (flagged rows removed).", "",
             "Temperature compensation fitted on train: " + ", ".join(f"{b}: f_exp = {c[1]:.4f} {c[0]:+.5f}*T Hz" for b, c in fit.items()), "",
             f"Scoring set: valid rows with >= {KMAX} valid rows of history in their sequence (same rows for every strategy). "
             f"Delays: median over crack sequences, from the first truly damaged row to the first alarm, in minutes (rows are {ROW_MIN:g} min apart).", "",
             f"Selection rule (fixed in advance): best validation macro-F1 with H1 <= {100 * H1_MAX:.0f} %.", "",
             "## Validation (selection)", "", md(fmt(val)), "",
             f"**Selected on validation:** `{best}`", "",
             "## Test (reported once, for the selected strategy and the references)", "",
             md(fmt(test.loc[[i for i in dict.fromkeys([best, "single window", "median K=6", "median K=12", "median K=24"]) if i in test.index]])), ""]
    out = Path(a.out) if a.out else dio.ROOT / "04_Donnees" / "dataset_documentation" / f"fog_aggregation_results_{a.version}.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines)); print(f"written {out}")


if __name__ == "__main__":
    main()
