"""Tests de l'ajustement robuste de la compensation en température (MAR-2, v1)."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.temperature_compensation.compensation import LinearCoef, TemperatureCompensator  # noqa: E402

DATA_V1 = ROOT / "04_Donnees" / "dataset_v1.csv"
TRUE_SLOPE, TRUE_INTERCEPT = -0.012, 7.0


def with_outliers(n=600, frac=0.10, seed=0):
    """Droite connue + bruit + une part d'aberrantes (mauvais pic FFT : f x 0,3 ... x 2,5)."""
    rng = np.random.default_rng(seed)
    t = rng.uniform(8, 30, n)
    f = TRUE_INTERCEPT + TRUE_SLOPE * t + rng.normal(0, 0.05, n)
    bad = rng.random(n) < frac
    f[bad] *= rng.choice([0.3, 0.5, 2.0, 2.5], size=int(bad.sum()))
    return t, f, bad


def test_robust_recovers_slope_where_ols_fails():
    t, f, _ = with_outliers()
    b = ["b1"] * len(t)
    ols = TemperatureCompensator.fit(t, f, b).coefs["b1"]
    rob = TemperatureCompensator.fit(t, f, b, robust=True).coefs["b1"]
    assert abs(rob.slope_hz_per_c - TRUE_SLOPE) < 0.002
    assert abs(rob.slope_hz_per_c - TRUE_SLOPE) < abs(ols.slope_hz_per_c - TRUE_SLOPE)
    assert rob.n_rejected >= 30 and rob.n_train + rob.n_rejected == len(t)


def test_robust_rejects_mostly_the_true_outliers():
    t, f, bad = with_outliers()
    m = TemperatureCompensator.fit(t, f, ["b1"] * len(t), robust=True)
    c = m.coefs["b1"]
    pred = c.slope_hz_per_c * t + c.intercept_hz
    kept_bad = int(np.sum(bad & (np.abs(f / pred - 1) < 0.1)))
    assert kept_bad <= 0.1 * bad.sum()


def test_default_is_the_historical_least_squares():
    t, f, _ = with_outliers()
    a = TemperatureCompensator.fit(t, f, ["b1"] * len(t)).coefs["b1"]
    slope, intercept = np.polyfit(t, f, 1)
    assert a.slope_hz_per_c == pytest.approx(slope) and a.intercept_hz == pytest.approx(intercept)
    assert a.n_rejected == 0 and a.n_train == len(t)


def test_perfect_line_does_not_crash_and_rejects_nothing():
    t = np.linspace(8, 30, 50)
    f = TRUE_INTERCEPT + TRUE_SLOPE * t
    c = TemperatureCompensator.fit(t, f, ["b1"] * 50, robust=True).coefs["b1"]
    assert c.n_rejected == 0 and c.slope_hz_per_c == pytest.approx(TRUE_SLOPE)


def test_buildings_are_robust_independently():
    t, f, _ = with_outliers(seed=1)
    t2, f2, _ = with_outliers(seed=2)
    f2 = f2 + 2.0                                   # autre bâtiment, autre fréquence
    m = TemperatureCompensator.fit(np.r_[t, t2], np.r_[f, f2], ["b1"] * len(t) + ["b2"] * len(t2), robust=True)
    assert m.coefs["b2"].intercept_hz - m.coefs["b1"].intercept_hz == pytest.approx(2.0, abs=0.1)


def test_bad_parameters_are_rejected():
    t, f, _ = with_outliers()
    with pytest.raises(ValueError):
        TemperatureCompensator.fit(t, f, ["b1"] * len(t), robust=True, clip_sigma=0)
    with pytest.raises(ValueError):
        TemperatureCompensator.fit(t, f, ["b1"] * len(t), robust=True, max_iter=0)


def test_save_load_keeps_n_rejected_and_old_files_still_load(tmp_path):
    t, f, _ = with_outliers()
    m = TemperatureCompensator.fit(t, f, ["b1"] * len(t), robust=True)
    p = m.save(tmp_path / "m.json")
    assert TemperatureCompensator.load(p).coefs["b1"].n_rejected == m.coefs["b1"].n_rejected
    d = json.loads(p.read_text(encoding="utf-8"))
    del d["coefs"]["b1"]["n_rejected"]                # ancien format (avant cette étape)
    p.write_text(json.dumps(d), encoding="utf-8")
    assert TemperatureCompensator.load(p).coefs["b1"].n_rejected == 0
    assert isinstance(LinearCoef(1.0, 2.0, 3, 0.5, 0.0, 1.0).n_rejected, int)


@pytest.mark.skipif(not DATA_V1.exists(), reason="dataset_v1 absent")
def test_real_v1_robust_is_better_than_ols_and_than_no_compensation():
    from ia.datasets.loader import load_dataset
    from ia.training.train_compensation_v1 import evaluate, gate, healthy_rows
    df = load_dataset(DATA_V1)
    df["gate_ok"] = gate(df)
    tr = healthy_rows(df, "train") & df["gate_ok"].to_numpy()
    val = df[healthy_rows(df, "val") & df["gate_ok"].to_numpy()]
    maes = {}
    for robust in (False, True):
        m = TemperatureCompensator.fit(df.loc[tr, "t_c"], df.loc[tr, "f_hz"], df.loc[tr, "bldg"], robust=robust)
        f_exp = np.array([m.coefs[b].expected(t) for b, t in zip(val["bldg"], val["t_c"])])
        maes[robust] = evaluate(f_exp, val)["mae_hz_vs_vraie_freq_saine"]
    med = df[tr].groupby("bldg")["f_hz"].median()
    flat = evaluate(val["bldg"].map(med).to_numpy(), val)["mae_hz_vs_vraie_freq_saine"]
    assert maes[True] < maes[False] and maes[True] < flat
    assert maes[True] < 0.01                          # moins de 0,01 Hz d'erreur sur la fréquence saine