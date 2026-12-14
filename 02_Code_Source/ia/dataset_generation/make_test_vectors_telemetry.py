"""Builds test_vectors_telemetry.json: IT-8 vectors for contract v3 (one telemetry = n_win windows, f_hz from the mean
magnitude spectrum). Python (features.py telemetry_features) and C++ (features_edge.h SpectrumAcc, scripts/it8_host.cpp)
must both match the expected values, computed by the INDEPENDENT features_reference.telemetry_features.
Windows are rounded to 7 decimals first, expected values computed from the rounded samples (9 significant digits).
Run from this folder:  python make_test_vectors_telemetry.py
"""
import json
import sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
PRE = HERE.parents[0] / "data_preprocessing"
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(PRE))
import gen_config as C
import params_loader
import features_reference as R
from generate_v1 import resonator

P = params_loader.load()
N, FS = C.WINDOW, C.FS_HZ
ROUND_DEC, MARGIN_FRAGILE = 7, 1.10
rng = np.random.default_rng(314)
V = []


def margin(x):
    """Top peak / largest peak more than 2 bins away, on the averaged spectrum (fragile vectors become informational)."""
    wins = [w - w.mean() for w in x.reshape(-1, N) if np.sqrt(np.mean((w - w.mean()) ** 2)) >= R.MIN_RMS]
    if not wins: return None
    mag = np.mean([np.abs(np.fft.rfft(w * R._HANN)) for w in wins], axis=0)
    k = R.K_MIN + int(np.argmax(mag[R.K_MIN:R.K_MAX + 1]))
    others = [mag[i] for i in range(R.K_MIN, R.K_MAX + 1) if abs(i - k) > 2]
    return float(mag[k] / max(others)) if others and max(others) > 0 else float("inf")


def add(name, x, note=""):
    x = np.round(np.asarray(x, dtype=np.float64), ROUND_DEC)
    assert x.size % N == 0
    exp = R.telemetry_features(x)
    deg = exp["crest"] == 0.0 and exp["f_hz"] == 0.0
    m = None if deg else margin(x)
    info = m is not None and m < MARGIN_FRAGILE
    if info: note = (note + " " if note else "") + f"[auto] top-2 peak ratio {m:.3f} < {MARGIN_FRAGILE}"
    V.append({"name": name, "note": note, "n_win": x.size // N, "window": [float(v) for v in x],
              "expected": {k: float(f"{v:.9g}") for k, v in exp.items()},
              "degenerate": bool(deg), "informational_f_hz": bool(info),
              "debug": {"peak_margin": None if m is None else round(m, 3)}})


def ambient(f, n_win=4, a=0.004, noise=C.MPU_NOISE_RMS_G):
    n = n_win * N
    return a * resonator(rng, f, n=n) + rng.normal(0, noise, n)


def shock(x, win, peak=0.2, f=6.84):
    n0 = win * N + 60; t = np.arange(x.size - n0) / FS
    x = x.copy(); x[n0:] += peak * np.exp(-t / C.SHOCK_TAU_S) * np.sin(2 * np.pi * f * t); return x


add("tel_ambient_6.84Hz", ambient(6.84), "building1 healthy, 4 windows")
add("tel_ambient_9.10Hz", ambient(9.10), "building2 healthy")
add("tel_damaged_6.63Hz", ambient(6.84 * 0.97), "d = 3 % (Surveillance)")
add("tel_disturbed_6.84Hz", ambient(6.84, noise=3 * C.MPU_NOISE_RMS_G), "disturbance x3 noise")
add("tel_shock_last_window", shock(ambient(6.84), 3), "0.2 g shock in window 4")
add("tel_shock_first_window", shock(ambient(6.84), 0), "0.2 g shock in window 1: in the average, flag OR marks it")
x = ambient(6.84); x[:N] = 0.98
add("tel_stuck_first_window", x, "window 1 degenerate: excluded from the average")
x = ambient(6.84); x[-N:] = 0.0
add("tel_dropout_last_window", x, "last window degenerate: crest = f_hz = 0")
add("tel_all_dropout", np.zeros(4 * N), "every window degenerate")
x = ambient(6.84); x[3 * N + 100] += 1.5
add("tel_spike_last_window", x, "1.5 g spike in window 4")
t = np.arange(4 * N) / FS
x = 0.005 * np.sin(2 * np.pi * (6.6 + 0.4 * t / t[-1]) * t) + rng.normal(0, 0.002, 4 * N)
add("tel_chirp_6.6_to_7.0Hz", x, "frequency drifting inside the telemetry")
add("tel_2_windows_6.84Hz", ambient(6.84, n_win=2), "n_win = 2 (cmd/model can change telemetry_every_n_windows)")
add("tel_8_windows_6.84Hz", ambient(6.84, n_win=8), "n_win = 8")
add("tel_1_window_6.84Hz", ambient(6.84, n_win=1), "n_win = 1: must equal the single-window contract")

doc = {"schema": 1, "kind": "telemetry", "params": "params.json (contract v3 telemetry_features)",
       "tolerance": {"rms_peak_crest_rel": P["tol_rel"]["rms"], "f_hz_abs": P["tol_f_hz"]},
       "rules": "window = n_win concatenated 256-sample windows. rms_g/peak_g/crest of the last window; f_hz from the mean Hann "
                "magnitude spectrum of the non-degenerate windows; degenerate=true: crest = f_hz = 0 and rms < min_rms_g.",
       "n": len(V), "vectors": V}
out = PRE / "test_vectors_telemetry.json"
out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
print(f"written {out}: {len(V)} vectors, {sum(v['informational_f_hz'] for v in V)} informational")
