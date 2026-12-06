"""Tests de l'extracteur de référence (contrat params.json)."""
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from ia.evaluation.edge_features_ref import (extract_features, frequency_from_power,  # noqa: E402
                                             hann_symmetric, load_params, power_spectrum)

P = load_params()
FS, N = P["sampling_rate_hz"], P["window_samples"]
T = np.arange(N) / FS


def test_hann_is_symmetric_and_zero_at_ends():
    w = hann_symmetric(N)
    assert w[0] == pytest.approx(0.0) and w[-1] == pytest.approx(0.0, abs=1e-12)
    np.testing.assert_allclose(w, w[::-1], atol=1e-12)


def test_sine_rms_peak_crest_and_frequency_within_tolerance():
    x = 0.01 * np.sin(2 * np.pi * 6.8 * T)
    f = extract_features(x, P)
    xc = x - x.mean()
    assert f["rms_g"] == pytest.approx(float(np.sqrt(np.mean(xc ** 2))), rel=1e-9)
    assert f["crest"] == pytest.approx(f["peak_g"] / f["rms_g"], rel=1e-12)
    assert abs(f["f_hz"] - 6.8) <= P["tolerance"]["f_hz_abs"]


@pytest.mark.parametrize("f0", [3.1, 6.8, 9.2, 14.7])
def test_frequency_accuracy_on_pure_tones(f0):
    f = extract_features(0.005 * np.sin(2 * np.pi * f0 * T + 0.3), P)
    assert abs(f["f_hz"] - f0) <= 0.05


def test_dc_offset_does_not_change_features():
    x = 0.01 * np.sin(2 * np.pi * 6.8 * T)
    a, b = extract_features(x, P), extract_features(x + 0.5, P)
    for k in a:
        assert b[k] == pytest.approx(a[k], rel=1e-9, abs=1e-12)


def test_degenerate_rule_flat_signal():
    f = extract_features(np.full(N, 0.3), P)
    assert f["crest"] == 0.0 and f["f_hz"] == 0.0 and f["rms_g"] < P["min_rms_g"]


def test_tone_outside_band_is_not_selected():
    x = 0.01 * np.sin(2 * np.pi * 30.0 * T) + 0.002 * np.sin(2 * np.pi * 8.0 * T)
    assert abs(extract_features(x, P)["f_hz"] - 8.0) <= 0.1


def test_fallback_50hz_still_in_band():
    t = np.arange(N) / 50.0
    f = extract_features(0.01 * np.sin(2 * np.pi * 6.8 * t), P, fs=50.0)
    assert abs(f["f_hz"] - 6.8) <= 0.05


def test_bad_inputs_are_rejected():
    with pytest.raises(ValueError):
        extract_features(np.zeros(N - 1), P)
    bad = np.zeros(N); bad[3] = np.nan
    with pytest.raises(ValueError):
        extract_features(bad, P)
    with pytest.raises(ValueError):
        power_spectrum(bad)
    with pytest.raises(ValueError):
        frequency_from_power(np.ones(10), 100.0, 256, band=(60.0, 70.0))


def test_averaging_spectra_reduces_frequency_scatter():
    """Garde-fou de la conclusion de l'étude : moyenner 4 spectres réduit la dispersion."""
    from ia.evaluation.freq_estimation_study import estimate
    single = estimate(100.0, 256, 1, 0.02, 0.0028, 400, 5, (1.0, 20.0)).std()
    avg4 = estimate(100.0, 256, 4, 0.02, 0.0028, 400, 5, (1.0, 20.0)).std()
    assert avg4 < 0.6 * single