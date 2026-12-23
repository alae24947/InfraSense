"""Checks features.py (or C++ results) against test vectors. Prints PASS/FAIL per vector; exit code 1 on any FAIL.

Usage (from this folder):
  python check_vectors.py                          # test_vectors.json, _extra.json, _telemetry.json vs features.py
  (a file with "kind": "telemetry" holds n_win concatenated windows per vector: features.telemetry_features, contract v3)
  python check_vectors.py test_vectors.json        # one file
  python check_vectors.py --results cpp_out.json   # compare the firmware role's numbers: {"vector_name": {"rms_g":..,"peak_g":..,"crest":..,"f_hz":..}}
"""
import argparse
import json
import sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import features as F
import params_loader

P = params_loader.load()


def rel_ok(got, exp, tol):
    return abs(got - exp) <= tol * max(abs(exp), 1e-12)


def check_vector(v, got, tol_rel, tol_f, min_rms):
    """Returns (status, detail). status in PASS / INFO / FAIL."""
    e = v["expected"]
    if v.get("degenerate") or (e["crest"] == 0.0 and e["f_hz"] == 0.0):
        ok = got["crest"] == 0.0 and got["f_hz"] == 0.0 and got["rms_g"] < min_rms
        return ("PASS" if ok else "FAIL"), f"degenerate: crest={got['crest']} f_hz={got['f_hz']} rms={got['rms_g']:.3g}"
    bad = [k for k in ("rms_g", "peak_g", "crest") if not rel_ok(got[k], e[k], tol_rel)]
    df = abs(got["f_hz"] - e["f_hz"])
    detail = (f"rms {got['rms_g']:.6g}/{e['rms_g']:.6g}  peak {got['peak_g']:.6g}/{e['peak_g']:.6g}  "
              f"crest {got['crest']:.6g}/{e['crest']:.6g}  f_hz {got['f_hz']:.4f}/{e['f_hz']:.4f} (d={df:.4f})")
    if bad:
        return "FAIL", "bad: " + ",".join(bad) + " | " + detail
    if df > tol_f:
        if v.get("informational_f_hz"):
            return "INFO", "f_hz differs (informational vector) | " + detail
        return "FAIL", "bad: f_hz | " + detail
    return "PASS", detail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--results", help="JSON with results from another implementation (e.g. C++)")
    a = ap.parse_args()
    files = [Path(f) for f in a.files] or [HERE / "test_vectors.json", HERE / "test_vectors_extra.json", HERE / "test_vectors_telemetry.json"]
    ext = json.loads(Path(a.results).read_text(encoding="utf-8")) if a.results else None
    counts = {"PASS": 0, "INFO": 0, "FAIL": 0}
    for fp in files:
        if not fp.exists():
            print(f"SKIP {fp.name}: not found")
            continue
        doc = json.loads(fp.read_text(encoding="utf-8"))
        tol = doc.get("tolerance", {})
        fn = F.telemetry_features if doc.get("kind") == "telemetry" else F.features
        tol_rel = tol.get("rms_peak_crest_rel", P["tol_rel"]["rms"])
        tol_f = tol.get("f_hz_abs", P["tol_f_hz"])
        print(f"\n== {fp.name}  (tol rel {tol_rel}, f_hz abs {tol_f}) ==")
        for v in doc["vectors"]:
            if ext is not None:
                if v["name"] not in ext:
                    print(f"  MISSING {v['name']}")
                    counts["FAIL"] += 1
                    continue
                got = ext[v["name"]]
            else:
                got = fn(np.array(v["window"]))
            st, detail = check_vector(v, got, tol_rel, tol_f, P["min_rms"])
            counts[st] += 1
            print(f"  {st:<4} {v['name']:<28} {detail}")
    print(f"\nSUMMARY: {counts['PASS']} PASS, {counts['INFO']} INFO, {counts['FAIL']} FAIL")
    sys.exit(1 if counts["FAIL"] else 0)


if __name__ == "__main__":
    main()