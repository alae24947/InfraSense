"""Implémentation DE RÉFÉRENCE (Python) de l'extraction de features définie par contract/params.json.

Une fenêtre brute de `window_samples` points d'accélération (g) -> rms_g, peak_g, crest, f_hz.
Le firmware ESP32 doit donner les mêmes valeurs aux tolérances de params.json
(rms/peak/crest : 0,1 % relatif ; f_hz : 0,01 Hz absolu).

Étapes : retrait de la moyenne -> rms/peak/crest sur le signal brut (sans Hann) ->
FFT du signal multiplié par Hann symétrique -> pic dans la bande [1 ; 20] Hz ->
interpolation parabolique sur le logarithme du module -> règle de dégénérescence.
Dépendance : numpy seulement.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np

DEFAULT_PARAMS = Path(__file__).resolve().parents[2] / "contract" / "params.json"


def load_params(path: Path | str = DEFAULT_PARAMS) -> Dict[str, Any]:
    p = json.loads(Path(path).read_text(encoding="utf-8"))
    for k in ("sampling_rate_hz", "window_samples", "fft_band_hz", "min_rms_g"):
        if k not in p:
            raise ValueError(f"params.json : clé manquante {k!r}")
    return p


def hann_symmetric(n: int) -> np.ndarray:
    """w[i] = 0,5 (1 - cos(2 pi i / (N-1))), i = 0..N-1 (définition du contrat)."""
    if n < 2:
        raise ValueError("n doit être >= 2")
    return 0.5 * (1.0 - np.cos(2.0 * np.pi * np.arange(n) / (n - 1)))


def power_spectrum(x, window: Optional[np.ndarray] = None) -> np.ndarray:
    """|FFT|^2 d'un signal sans moyenne, multiplié par la fenêtre (Hann par défaut)."""
    x = np.asarray(x, dtype=np.float64)
    if not np.isfinite(x).all():
        raise ValueError("La fenêtre contient des NaN ou des infinis.")
    w = hann_symmetric(len(x)) if window is None else window
    return np.abs(np.fft.rfft((x - x.mean()) * w)) ** 2


def frequency_from_power(power, fs: float, n: int, band=(1.0, 20.0)) -> float:
    """Pic du spectre dans la bande, affiné par parabole sur le log du module. 0.0 si impossible."""
    power = np.asarray(power, dtype=np.float64)
    freqs = np.arange(len(power)) * fs / n
    idx = np.where((freqs >= band[0]) & (freqs <= band[1]))[0]
    if len(idx) == 0:
        raise ValueError("Bande de fréquences vide pour ces paramètres.")
    k = int(idx[np.argmax(power[idx])])
    if power[k] <= 0.0:
        return 0.0
    if k == 0 or k == len(power) - 1 or power[k - 1] <= 0.0 or power[k + 1] <= 0.0:
        return float(freqs[k])                       # bord : pas d'interpolation possible
    a, b, c = (0.5 * np.log(power[k - 1]), 0.5 * np.log(power[k]), 0.5 * np.log(power[k + 1]))
    den = a - 2.0 * b + c
    delta = 0.0 if den == 0.0 else 0.5 * (a - c) / den
    return float((k + delta) * fs / n)


def extract_features(x, params: Optional[Dict[str, Any]] = None, fs: Optional[float] = None) -> Dict[str, float]:
    """Features d'UNE fenêtre brute. `fs` permet de tester le repli à 50 Hz."""
    p = params or load_params()
    fs = float(fs if fs is not None else p["sampling_rate_hz"])
    x = np.asarray(x, dtype=np.float64)
    if x.shape != (int(p["window_samples"]),):
        raise ValueError(f"{p['window_samples']} échantillons attendus, reçu forme {x.shape}.")
    if not np.isfinite(x).all():
        raise ValueError("La fenêtre contient des NaN ou des infinis.")
    xc = x - x.mean()
    rms = float(np.sqrt(np.mean(xc ** 2)))
    peak = float(np.max(np.abs(xc)))
    if rms < float(p["min_rms_g"]):
        return {"rms_g": rms, "peak_g": peak, "crest": 0.0, "f_hz": 0.0}
    f = frequency_from_power(power_spectrum(x), fs, len(x), tuple(p["fft_band_hz"]))
    return {"rms_g": rms, "peak_g": peak, "crest": peak / rms, "f_hz": f}