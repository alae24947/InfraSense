"""Tests de la compensation en température (MAR-2)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "02_Code_Source"))  # pour importer le package fog

from fog.temperature_compensation.compensation import TemperatureCompensator  # noqa: E402

DATA = ROOT / "04_Donnees" / "dataset_v0.csv"


def synthetic(n=60, seed=0):
    rng = np.random.default_rng(seed)
    t = rng.uniform(10, 30, n)
    return t, 7.0 - 0.012 * t + rng.normal(0, 0.001, n)


def test_fit_recovers_known_slope():
    t, f = synthetic()
    m = TemperatureCompensator.fit(t, f, ["b1"] * len(t))
    c = m.coefs["b1"]
    assert c.slope_hz_per_c == pytest.approx(-0.012, abs=5e-4)
    assert c.intercept_hz == pytest.approx(7.0, abs=2e-2)


def test_compensate_on_the_line_gives_zero_residual():
    t, f = synthetic()
    m = TemperatureCompensator.fit(t, f, ["b1"] * len(t))
    f_exp, resid = m.compensate(20.0, m.coefs["b1"].expected(20.0), "b1")
    assert resid == pytest.approx(0.0, abs=1e-9)
    assert f_exp == pytest.approx(m.coefs["b1"].expected(20.0))


def test_frequency_drop_gives_negative_residual_and_ratio_below_one():
    t, f = synthetic()
    m = TemperatureCompensator.fit(t, f, ["b1"] * len(t))
    f_exp, _ = m.compensate(20.0, 7.0, "b1")
    _, resid = m.compensate(20.0, 0.95 * f_exp, "b1")
    assert resid < 0
    assert m.ratio(20.0, 0.95 * f_exp, "b1") == pytest.approx(0.95)


def test_two_buildings_keep_separate_coefficients():
    t, f = synthetic()
    bl = ["b1"] * len(t) + ["b2"] * len(t)
    m = TemperatureCompensator.fit(np.r_[t, t], np.r_[f, f + 2.0], bl)
    assert m.compensate(20, 7.0, "b1")[0] != pytest.approx(m.compensate(20, 7.0, "b2")[0])
    with pytest.raises(ValueError):
        m.compensate(20, 7.0)  # bldg obligatoire quand il y a plusieurs bâtiments


def test_unknown_building_is_rejected():
    t, f = synthetic()
    m = TemperatureCompensator.fit(t, f, ["b1"] * len(t))
    with pytest.raises(KeyError):
        m.compensate(20, 7.0, "building9")


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_non_finite_inputs_are_rejected(bad):
    t, f = synthetic()
    m = TemperatureCompensator.fit(t, f, ["b1"] * len(t))
    with pytest.raises(ValueError):
        m.compensate(bad, 7.0, "b1")
    with pytest.raises(ValueError):
        m.compensate(20.0, bad, "b1")


def test_fit_rejects_too_few_rows_and_narrow_range():
    with pytest.raises(ValueError):
        TemperatureCompensator.fit([10, 20], [7, 6.9], ["b1", "b1"])
    with pytest.raises(ValueError):
        TemperatureCompensator.fit(np.full(30, 20.0) + np.arange(30) * 0.01, np.ones(30), ["b1"] * 30)


def test_save_load_roundtrip(tmp_path):
    t, f = synthetic()
    m = TemperatureCompensator.fit(t, f, ["b1"] * len(t))
    m.card = {"name": "x", "version": "t"}
    p = m.save(tmp_path / "m.json")
    m2 = TemperatureCompensator.load(p)
    assert m2.compensate(18.0, 6.8, "b1") == pytest.approx(m.compensate(18.0, 6.8, "b1"))
    assert m2.card["name"] == "x"


@pytest.mark.skipif(not DATA.exists(), reason="dataset_v0.csv absent")
def test_real_data_healthy_val_ratio_is_close_to_one_without_f_healthy():
    df = pd.read_csv(DATA).drop(columns=["f_healthy_hz"])  # prouve l'absence de fuite
    tr = df[(df.split == "train") & (df.regime == "healthy")]
    va = df[(df.split == "val") & (df.regime == "healthy")]
    m = TemperatureCompensator.fit(tr.t_c, tr.f_hz, tr.bldg)
    r = m.compensate_frame(va)["ratio"]
    assert abs(r.mean() - 1.0) < 0.005
    assert r.std() < 0.01
    assert r.min() > 0.97