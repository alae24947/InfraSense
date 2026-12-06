"""Étude [I] : précision de f_hz selon le contrat params.json, sur un signal réaliste.

Lancement (depuis 02_Code_Source, venv actif) :
    python ia/evaluation/freq_estimation_study.py

Question : l'erreur de ~0,006 Hz (sinus + bruit) tient-elle pour une structure excitée au hasard ?
Modèle [I] (hypothèses, toutes affichées) : oscillateur à 1 degré de liberté (f0 = 6,8 Hz, amortissement
zeta), excitation en bruit blanc, rms modal 4 mg (médiane du dataset), bruit capteur blanc.
Méthodes comparées : 1 fenêtre (contrat actuel) ; moyenne des spectres de 4 ou 16 fenêtres ; fenêtre longue.
Les chiffres sont INDICATIFS (simulation) : ils ne remplacent pas une mesure sur structure réelle.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from scipy.signal import lfilter

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from ia.evaluation.edge_features_ref import (extract_features, frequency_from_power,  # noqa: E402
                                             hann_symmetric, load_params, power_spectrum)

F0, RMS_MODAL, SENSOR_MG = 6.8, 0.004, 0.0028
OUT = ROOT / "02_Code_Source" / "ia" / "evaluation" / "results" / "freq_estimation_study.json"


def oscillator(fs, f0, zeta, rms, sensor, n, rng):
    th = 2 * np.pi * f0 / fs * np.sqrt(1 - zeta ** 2)
    r = np.exp(-zeta * 2 * np.pi * f0 / fs)
    y = lfilter([1.0], [1.0, -2 * r * np.cos(th), r * r], rng.normal(size=n + 2000))[2000:]
    return y * (rms / y.std()) + sensor * rng.normal(size=n)


def estimate(fs, n_win, n_avg, zeta, sensor, n_tele, seed, band):
    """n_tele estimations ; chacune = pic du spectre moyen de n_avg fenêtres de n_win points."""
    rng = np.random.default_rng(seed)
    blocks = oscillator(fs, F0, zeta, RMS_MODAL, sensor, n_tele * n_avg * n_win, rng).reshape(n_tele, n_avg, n_win)
    w = hann_symmetric(n_win)
    est = np.array([frequency_from_power(sum(power_spectrum(x, w) for x in b) / n_avg, fs, n_win, band)
                    for b in blocks])
    return est - F0


def summarize(err, group=6):
    med = np.array([np.median(err[i:i + group]) for i in range(0, len(err) - group + 1, group)])
    return {"std_hz": float(err.std()), "bias_hz": float(err.mean()), "max_abs_hz": float(np.abs(err).max()),
            "std_median6_hz": float(med.std()), "std_median6_pct": float(100 * med.std() / F0)}


def main() -> None:
    p = load_params()
    fs, n, band = float(p["sampling_rate_hz"]), int(p["window_samples"]), tuple(p["fft_band_hz"])
    print(f"Contrat : fs={fs:g} Hz, N={n} ({n / fs:.2f} s), bande {band}, pas de bin {fs / n:.3f} Hz")
    print(f"Hypothèses [I] : f0={F0} Hz, rms modal={RMS_MODAL * 1000:g} mg, bruit capteur={SENSOR_MG * 1000:g} mg, "
          f"excitation blanche. Seuils : Surveillance -2 % = {0.02 * F0:.3f} Hz, Danger -6 % = {0.06 * F0:.3f} Hz\n")
    res = {}

    # A. reproduction de la revendication « 0,006 Hz » : sinus + bruit
    rng = np.random.default_rng(2)
    t = np.arange(n) / fs
    e = np.array([extract_features(np.sin(2 * np.pi * F0 * t + rng.uniform(0, 6.28)) + 0.1 * rng.normal(size=n),
                                   p)["f_hz"] for _ in range(2000)]) - F0
    res["sinus_bruit_10pct"] = {"std_hz": float(e.std()), "max_abs_hz": float(np.abs(e).max())}
    print(f"A. Sinus + 10 % de bruit : std = {e.std():.4f} Hz, max = {np.abs(e).max():.4f} Hz (tolérance contrat 0,01 Hz)\n")

    # B. structure excitée au hasard
    print(f"B. Oscillateur excité au hasard (1500 estimations par ligne)")
    print(f"{'amort.':>7} {'méthode':<34}{'std':>8}{'|err|max':>10}{'std méd.6':>11}{'(en %)':>8}")
    for zeta in (0.01, 0.02, 0.05):
        for name, nw, na in [("1 fenêtre 256 (contrat v2)", n, 1), ("moyenne spectres 4 fenêtres", n, 4),
                             ("moyenne spectres 16 fenêtres", n, 16), ("1 fenêtre 1024", 4 * n, 1)]:
            s = summarize(estimate(fs, nw, na, zeta, SENSOR_MG, 1500, 5, band))
            res[f"zeta{zeta}|{name}"] = s
            print(f"{zeta:>7.2f} {name:<34}{s['std_hz']:>8.3f}{s['max_abs_hz']:>10.3f}"
                  f"{s['std_median6_hz']:>11.3f}{s['std_median6_pct']:>7.2f}%")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"label": "[I] simulation, hypothèses dans le script", "results": res},
                              indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("\nÉcrit :", OUT)


if __name__ == "__main__":
    main()