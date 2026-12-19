"""Wokwi serial coherence check (Jalon 3 task D2).

Parses the [TEL] lines of the Wokwi serial captures (03_Simulation/serial/*.txt) and compares them,
row by row (i-th [TEL] line vs i-th dataset row), with the mapping:
  rms -> rms_g, peak -> peak_g, crest -> crest, f_hz -> f_hz, T -> t_c, crack -> crack_mm
(d and infer have no dataset counterpart; flags is compared only if the dataset has a flags column).

Usage: python 02_Code_Source/scripts/test_wokwi_serial_coherence.py [--dataset {v1,v2,v3}] capture1.txt [capture2.txt ...]
The script prints, per compared field, the max absolute difference between the serial value and the dataset value.
Exit code 0 as long as the script ran (it is a report, not a pass/fail test).
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ia" / "data_preprocessing"))
import dataset_io as dio

# [TEL] seq=0 rms=0.00492 peak=0.0115 crest=2.332 f_hz=6.8402 (f_sim=6.8400) T=20.0 crack=0.000 d=0.000 flags=100 infer=20522 us
TEL_RE = re.compile(
    r"\[TEL\] seq=(\d+)\s+"
    r"rms=([-\d.]+)\s+peak=([-\d.]+)\s+crest=([-\d.]+)\s+"
    r"f_hz=([-\d.]+)(?:\s+\(f_sim=[-\d.]+\))?\s+"
    r"T=([-\d.]+)\s+crack=([-\d.]+)\s+d=([-\d.]+)\s+"
    r"flags=(\d+)(?:\s+infer=(\d+)\s+us)?"
)

# serial field -> dataset column
FLOAT_MAP = {"rms": "rms_g", "peak": "peak_g", "crest": "crest", "f_hz": "f_hz", "T": "t_c", "crack": "crack_mm"}


def parse_tel_line(line):
    """Parse one [TEL] line; return the serial fields (seq, rms, peak, crest, f_hz, T, crack, flags) or None."""
    m = TEL_RE.search(line)
    if not m:
        return None
    return {
        "seq": int(m.group(1)),
        "rms": float(m.group(2)),
        "peak": float(m.group(3)),
        "crest": float(m.group(4)),
        "f_hz": float(m.group(5)),
        "T": float(m.group(6)),
        "crack": float(m.group(7)),
        "flags": int(m.group(9)),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="Wokwi serial coherence check (D2)")
    ap.add_argument("--dataset", default="v1", choices=["v1", "v2", "v3"],
                    help="dataset version to compare against (choices: v1, v2, v3; default v1)")
    ap.add_argument("captures", nargs="+", help="serial capture files, e.g. 03_Simulation/serial/task1_boot.txt")
    args = ap.parse_args(argv)

    df = dio.load(args.dataset)
    # columns to compare: dataset columns corresponding to parsed serial fields
    float_cols = [c for c in FLOAT_MAP.values() if c in df.columns]
    compare_cols = list(float_cols)
    if "flags" in df.columns:
        compare_cols.append("flags")

    max_diff = {c: 0.0 for c in float_cols}
    n_flags_mismatch = 0
    n_pairs = 0

    for cap in args.captures:
        lines = []
        for l in Path(cap).read_text(encoding="utf-8", errors="replace").splitlines():
            if l.startswith("[TEL]"):
                r = parse_tel_line(l)
                if r is not None:
                    lines.append(r)
        n = min(len(lines), len(df))
        for i in range(n):
            s = lines[i]
            d = df.iloc[i]
            n_pairs += 1
            for k, c in FLOAT_MAP.items():
                if c in df.columns:
                    diff = abs(s[k] - float(d[c]))
                    if diff > max_diff[c]:
                        max_diff[c] = diff
            if "flags" in df.columns and s["flags"] != int(d["flags"]):
                n_flags_mismatch += 1

    print(f"compared {n_pairs} row(s) (order-matched serial lines vs dataset rows)")
    print(f"{'field':12} {'max_abs_diff':>14}")
    for c in float_cols:
        print(f"{c:12} {max_diff[c]:14.6f}")
    if "flags" in df.columns:
        print(f"{'flags':12} mismatches: {n_flags_mismatch} / {n_pairs}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
