"""Independent reference implementation of the Edge feature contract.

Purpose: cross-check the repo's features.py (IT-8 style parity on the Python side)
and let the generator run if features.py is unavailable. It is NOT the contract:
contract/params.json is. Constants are read from it.

Returns a dict: rms_g, peak_g, crest, f_hz.
"""
import sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import params_loader

P = params_loader.load()
FS, N, FMIN, FMAX, MIN_RMS = P["fs"], P["n"], P["fmin"], P["fmax"], P["min_rms"]
_HANN = np.hanning(N)    # contract: numpy.hanning (symmetric, N-1). NOT scipy.signal.get_window (periodic)
_DF = FS / N
K_MIN = int(np.ceil(FMIN / _DF))     # 3
K_MAX = int(np.floor(FMAX / _DF))    # 51


def features(x):
    x = np.asarray(x, dtype=np.float64)
    if x.size < N:
        raise ValueError(f"need {N} samples, got {x.size}")
    x = x[:N]
    x = x - x.mean()
    rms = float(np.sqrt(np.mean(x * x)))
    peak = float(np.max(np.abs(x)))
    if rms < MIN_RMS:
        return {"rms_g": rms, "peak_g": peak, "crest": 0.0, "f_hz": 0.0}
    crest = peak / rms
    return {"rms_g": rms, "peak_g": peak, "crest": float(crest), "f_hz": _f(np.abs(np.fft.rfft(x * _HANN)))}


def _f(mag):
<<<<<<< HEAD
=======
    # B3/P6: if the DOMINANT peak of the whole spectrum is outside [FMIN,FMAX], f_hz is invalid (0).
    if not (FMIN <= int(np.argmax(mag)) * _DF <= FMAX):
        return 0.0
>>>>>>> origin/main
    k = K_MIN + int(np.argmax(mag[K_MIN:K_MAX + 1]))
    a, b, c = mag[k - 1], mag[k], mag[k + 1]
    delta = 0.0
    if a > 0 and b > 0 and c > 0:                 # rule: any magnitude <= 0 -> delta = 0 (no epsilon)
        la, lb, lc = np.log(a), np.log(b), np.log(c)
        d = la - 2.0 * lb + lc
        if d != 0.0:
            delta = 0.5 * (la - lc) / d
    return float((k + delta) * _DF)


def telemetry_features(x):
    """Contract v3 (independent of features.py): last-window rms/peak/crest; f_hz from the mean Hann magnitude
    spectrum of the non-degenerate windows; 0 if the last window is degenerate."""
    x = np.asarray(x, dtype=np.float64)
    if x.size < N or x.size % N:
        raise ValueError(f"telemetry needs a multiple of {N} samples, got {x.size}")
    wins = [w - w.mean() for w in x.reshape(-1, N)]
    out = features(x[-N:])
    if out["crest"] == 0.0:
        return out
    mags = [np.abs(np.fft.rfft(w * _HANN)) for w in wins if np.sqrt(np.mean(w * w)) >= MIN_RMS]
    out["f_hz"] = _f(np.mean(mags, axis=0))
    return out