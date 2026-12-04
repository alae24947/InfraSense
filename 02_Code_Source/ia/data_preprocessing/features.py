"""
features.py - shared feature code (contract section 4.4), version 2.
The ESP32 firmware (C++) must give the SAME numbers as this file.

Input : one raw window of acceleration in g (X axis), 256 samples.
Output: rms_g, peak_g, crest, f_hz

Rules (read from params.json):
  1. keep the first 256 samples
  2. remove the mean of the window (removes gravity / sensor offset)
  3. NO smoothing before the features
  4. rms_g  = sqrt(mean(x^2))          (on the mean-removed window, no FFT window)
     peak_g = max(|x|)
     crest  = peak_g / rms_g
  5. f_hz   : multiply the mean-removed window by a Hann window
              w[i] = 0.5*(1-cos(2*pi*i/(N-1))), take the FFT magnitude,
              find the largest bin between 1 and 20 Hz, then refine with a
              parabola through the LOG of the 3 magnitudes around the peak
  6. degenerate window (rms_g < min_rms_g): crest = 0 and f_hz = 0
"""
import json
from pathlib import Path
import numpy as np


_PARAMS_FILE = Path(__file__).resolve().parents[2] / "contract" / "params.json"

_PARAMS_CACHE = {}


def load_params(path=_PARAMS_FILE):
    """Read params.json once per path (features() is called for every window)."""
    key = str(path)
    if key not in _PARAMS_CACHE:
        with open(path, encoding="utf-8") as f:
            _PARAMS_CACHE[key] = json.load(f)
    return _PARAMS_CACHE[key]


def hann(n):
    i = np.arange(n)
    return 0.5 * (1.0 - np.cos(2.0 * np.pi * i / (n - 1)))


def features(x, params=None):
    p = params or load_params()
    fs = p["sampling_rate_hz"]
    n = p["window_samples"]
    lo, hi = p["fft_band_hz"]

    x = np.asarray(x, dtype=float)
    if x.size < n:
        raise ValueError(f"window needs {n} samples, got {x.size}")
    x = x[:n]
    x = x - x.mean()

    rms = float(np.sqrt(np.mean(x ** 2)))
    peak = float(np.max(np.abs(x)))
    if rms < p["min_rms_g"]:
        return dict(rms_g=rms, peak_g=peak, crest=0.0, f_hz=0.0)
    crest = peak / rms

    mag = np.abs(np.fft.rfft(x * hann(n)))
    freqs = np.fft.rfftfreq(n, 1.0 / fs)
    band = np.where((freqs >= lo) & (freqs <= hi))[0]
    k = int(band[np.argmax(mag[band])])
    a, b, c = mag[k - 1], mag[k], mag[k + 1]
    if min(a, b, c) <= 0:
        delta = 0.0
    else:
        a, b, c = np.log(a), np.log(b), np.log(c)
        d = a - 2 * b + c
        delta = 0.5 * (a - c) / d if d != 0 else 0.0
    f_hz = (k + delta) * fs / n

    return dict(rms_g=rms, peak_g=peak, crest=crest, f_hz=float(f_hz))


if __name__ == "__main__":
    t = np.arange(256) / 100
    demo = 0.006 * np.sin(2 * np.pi * 6.84 * t) + 0.01
    print(features(demo))
