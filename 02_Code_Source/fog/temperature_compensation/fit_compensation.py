"""Fits the Fog temperature compensation f_exp(T) = a + b*T per building on dataset v2 TRAIN rows only
(state 0, not flagged, f_hz > 0, one 3-MAD pass): the method of ia/evaluation/fog_aggregation_study.py, reused as is.
Writes compensation_v2.json next to this file; the Fog service loads it.  [M-syn]: fitted on synthetic data.
Usage: python 02_Code_Source/fog/temperature_compensation/fit_compensation.py [--version v2]
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
IA = HERE.parents[1] / "ia"
sys.path.insert(0, str(IA / "data_preprocessing")); sys.path.insert(0, str(IA / "evaluation"))
import dataset_io as dio                       # noqa: E402
from fog_aggregation_study import compensation  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--version", default="v2"); a = ap.parse_args()
    df = dio.add_flags(dio.load(a.version))
    fit = compensation(df[df.split == "train"])
    out = {"schema": 1, "model": "f_exp(T) = a + b*T (Hz, degC)", "source": f"dataset_{a.version} train split, 3-MAD",
           "label": "[M-syn] synthetic data; slope sign is an assumption for masonry (README P23)",
           "thresholds": {"d_surveillance": dio.D_SURVEILLANCE, "d_danger": dio.D_DANGER},
           "buildings": {b: {"a": float(c[1]), "b": float(c[0]), "f20_hz": float(c[1] + 20 * c[0])} for b, c in fit.items()}}
    p = HERE / f"compensation_{a.version}.json"
    p.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out["buildings"], indent=1)); print(f"wrote {p}")
