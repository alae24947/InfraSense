"""Builds test_vectors_extra.json (v2): raw windows + expected features for IT-8 (Python vs C++).
Windows are rounded to 7 decimals FIRST, expected values are computed from the rounded window (9 significant digits).
Run from this folder:  python make_test_vectors_extra.py
"""
import json
import sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
CODE = HERE.parents[1]                                   # 02_Code_Source
PRE = CODE / "ia" / "data_preprocessing"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(PRE))
import gen_config as C
import params_loader
import features_reference as R
from generate_v1 import resonator       # single definition of the window model (was duplicated here)

P = params_loader.load()
ROUND_DEC = 7
MARGIN_FRAGILE = 1.10


def peak_info(x):
    x = x - x.mean()
    mag = np.abs(np.fft.rfft(x * R._HANN))
    k = R.K_MIN + int(np.argmax(mag[R.K_MIN:R.K_MAX + 1]))
    others = [mag[i] for i in range(R.K_MIN, R.K_MAX + 1) if abs(i - k) > 2]
    second = max(others) if others else 0.0
    return k, float(mag[k] / second) if second > 0 else float("inf")


def sig9(v):
    return float(f"{v:.9g}")


rng = np.random.default_rng(99)
t = np.arange(C.WINDOW) / C.FS_HZ
V = []


def add(name, x, note="", informational=False):
    x = np.round(np.asarray(x, dtype=np.float64)[:C.WINDOW], ROUND_DEC)
    exp = R.features(x)
    degenerate = exp["crest"] == 0.0 and exp["f_hz"] == 0.0
    k, margin = (None, None) if degenerate else peak_info(x)
    if margin is not None and margin < MARGIN_FRAGILE:
        informational = True
        note = (note + " " if note else "") + f"[auto] top-2 peak ratio {margin:.3f} < {MARGIN_FRAGILE}"
    V.append({
        "name": name, "note": note,
        "window": [float(v) for v in x],
        "expected": {kk: sig9(vv) for kk, vv in exp.items()},
        "degenerate": bool(degenerate),
        "informational_f_hz": bool(informational),
        "debug": {"peak_bin": k, "peak_margin": None if margin is None else round(margin, 3),
                  "parabola_bins": None if k is None else [k - 1, k, k + 1],
                  "parabola_uses_bin_outside_band": None if k is None else bool(k - 1 < R.K_MIN or k + 1 > R.K_MAX)},
    })


for f in (1.0, 1.2, 2.0, 3.0, 5.0, 6.84, 9.10, 12.0, 15.0, 19.5, 20.0):
    add(f"clean_sine_{f}Hz", 0.004 * np.sin(2 * np.pi * f * t + rng.uniform(0, 6.28)))
for f in (6.84, 9.10):
    for i in range(4):
        add(f"damped_{f}Hz_{i}", 0.004 * resonator(rng, f) + rng.normal(0, C.MPU_NOISE_RMS_G, C.WINDOW))
for i in range(4):
    add(f"noise_only_{i}", rng.normal(0, C.MPU_NOISE_RMS_G, C.WINDOW), "f_hz meaningless: no clear in-band peak", informational=True)
add("out_of_band_25Hz", 0.004 * np.sin(2 * np.pi * 25 * t), "leakage peak inside the band: f_hz fake", informational=True)
for i, pk in enumerate((0.03, 0.05, 0.08, 0.15, 0.30)):
    x = 0.004 * resonator(rng, 6.84) + rng.normal(0, C.MPU_NOISE_RMS_G, C.WINDOW)
    n0 = 60 + 10 * i
    x[n0:] += pk * np.exp(-np.arange(C.WINDOW - n0) / 25) * np.sin(2 * np.pi * 6.84 * np.arange(C.WINDOW - n0) / 100)
    add(f"shock_{pk}g", x)
add("flat_0.98", np.full(C.WINDOW, 0.98), "rule: crest=0, f_hz=0")
add("zeros", np.zeros(C.WINDOW), "rule: crest=0, f_hz=0")
add("flat_float_residue", 0.98 + rng.choice([-3e-7, 0.0, 3e-7], C.WINDOW), "rms<1e-6 but not exactly 0: float32 residue test for C++")
for i in range(3):
    x = 0.004 * resonator(rng, 6.84) + rng.normal(0, C.MPU_NOISE_RMS_G, C.WINDOW)
    for j in rng.choice(C.WINDOW, 2, replace=False):
        x[j] += rng.choice([-1, 1]) * rng.uniform(1, 2)
    add(f"spike_fault_{i}", x, "spike: f_hz not reliable", informational=True)
for A in (0.001, 0.002, 0.02, 0.1):
    add(f"amplitude_{A}g_sine_9Hz", A * np.sin(2 * np.pi * 9 * t))

doc = {
    "schema": 1,
    "params": "params.json",
    "tolerance": {"rms_peak_crest_rel": P["tol_rel"]["rms"], "f_hz_abs": P["tol_f_hz"]},
    "rules": ("rms_g/peak_g/crest: relative tolerance. f_hz: absolute tolerance, but only decisive when "
              "informational_f_hz is false. degenerate=true: expect crest=0, f_hz=0 and rms < min_rms_g (1e-6); "
              "rms/peak values are not compared."),
    "n": len(V),
    "vectors": V,
}
out = PRE / "test_vectors_extra.json"
out.write_text(json.dumps(doc, indent=1), encoding="utf-8")
print(len(V), "vectors ->", out, f"{out.stat().st_size / 1e3:.0f} KB")
print("informational f_hz:", [v["name"] for v in V if v["informational_f_hz"]])
print("degenerate:", [v["name"] for v in V if v["degenerate"]])