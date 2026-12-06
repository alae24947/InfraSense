"""Tests J2 (4 déc.) : pipeline Fog v1 (compensation v1 + régression logistique multi-échelle + baseline k=12).

Couvre : bugs corrigés (drapeaux Edge, champs null, historique partagé), parité streaming / hors ligne,
causalité, robustesse aux pannes du capteur de fissure, format des modèles, garde-fou de performance
sur VAL (le split test n'est jamais lu).
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.anomaly_detection import inference as inf_mod  # noqa: E402
from fog.anomaly_detection.advanced import DEFAULT_MODEL_PATH, DriftModel  # noqa: E402
from fog.anomaly_detection.baseline import BaselineDetector, load_thresholds, state_from  # noqa: E402
from fog.anomaly_detection.features import ALL_FEATURES_V2, FEATURES, MultiScaleTracker  # noqa: E402
from fog.anomaly_detection.inference import FogInference, check_validity, infer, normalize_bldg  # noqa: E402
from fog.temperature_compensation import (DEFAULT_MODEL_PATH as COMP_PATH, LinearCoef,  # noqa: E402
                                          TemperatureCompensator, load_default)
from ia.datasets.loader import load_dataset  # noqa: E402
from ia.evaluation.fog_metrics import evaluate_states  # noqa: E402

DATA_V1 = ROOT / "04_Donnees" / "dataset_v1.csv"
MULTI = ["ratio_med4", "ratio_med12", "ratio_med24", "ratio_trend"]
F_OK = 6.95          # building1 sain vers 20 °C (f attendue ≈ 6,83 Hz)


@pytest.fixture(scope="module")
def v1_tv():
    df = load_dataset(DATA_V1)
    df = df[df["split"].isin(["train", "val"])].reset_index(drop=True)      # test jamais lu
    df["usable"] = [check_validity(r.t_c, r.f_hz, r.crack_mm, r.rms_g, r.peak_g, r.crest) is None
                    for r in df.itertuples()]
    return df


# ------------------------------------------------------------------ 1. validité (bugs corrigés)
def test_edge_fault_false_cannot_validate_a_physically_impossible_frequency():
    # contrat Edge : rms < min_rms_g => f_hz = 0. Avant J2, fault=False court-circuitait le contrôle -> faux Danger.
    assert check_validity(20.0, 0.0, 0.30, fault=False) == "sensor_fault"
    assert check_validity(20.0, 6.9, 12.5, fault=False) == "sensor_fault"


def test_edge_shock_false_cannot_hide_a_visible_shock():
    assert check_validity(20.0, 6.9, 0.30, peak_g=0.2, shock=False) == "shock"


def test_edge_flags_still_add_invalidity_and_accept_strings():
    assert check_validity(20.0, 6.9, 0.30, fault="true") == "sensor_fault"
    assert check_validity(20.0, 6.9, 0.30, shock=1) == "shock"
    assert check_validity(20.0, 6.9, 0.30, shock="false", fault=0) is None


@pytest.mark.parametrize("bad", [None, "abc", float("nan"), float("inf")])
def test_null_or_text_fields_are_invalid_not_a_crash(bad):
    assert check_validity(bad, 6.9, 0.30) == "non_finite"
    assert check_validity(20.0, 6.9, 0.30, rms_g=bad if bad is not None else "x") == "non_finite"


def test_message_with_null_value_returns_stale_state():
    eng = FogInference()
    r = infer({"node_id": "n1", "bldg": "building1", "t_c": None, "f_hz": 6.9, "crack_mm": 0.3}, engine=eng)
    assert r["valid"] is False and r["invalid_reason"] == "non_finite" and r["state"] == 0


def test_numeric_strings_are_accepted():
    r = FogInference().infer("a", "building1", "20.0", "6.95", "0.30")
    assert r["valid"] and r["state"] == 0


# ------------------------------------------------------------------ 2. clés, bâtiments, état périmé
def test_without_node_id_each_building_has_its_own_history():
    eng = FogInference()
    for _ in range(14):
        infer({"bldg": "building1", "t_c": 20.0, "f_hz": 6.2, "crack_mm": 0.3}, engine=eng)   # b1 en baisse forte
    r = infer({"bldg": "building2", "t_c": 20.0, "f_hz": 9.12, "crack_mm": 0.3}, engine=eng)  # b2 sain
    assert r["key"] == "building2" and r["state"] == 0


def test_building_name_is_normalized():
    assert normalize_bldg(" B1 ") == "building1" and normalize_bldg("building2") == "building2"
    r = infer({"node_id": "x", "bldg": "b1", "t_c": 20.0, "f_hz": F_OK, "crack_mm": 0.3}, engine=FogInference())
    assert r["valid"] and r["bldg"] == "building1"


def test_stale_count_increments_and_resets():
    eng = FogInference()
    eng.infer("a", "building1", 20.0, F_OK, 0.30)
    counts = [eng.infer("a", "building1", 20.0, F_OK, 0.30, peak_g=0.3)["stale_count"] for _ in range(3)]
    assert counts == [1, 2, 3]
    assert eng.infer("a", "building1", 20.0, F_OK, 0.30)["stale_count"] == 0


def test_warmup_flag_until_twelve_valid_windows():
    eng = FogInference()
    flags = [eng.infer("a", "building1", 20.0, F_OK, 0.30)["warmup"] for _ in range(13)]
    assert all(flags[:11]) and not flags[11] and not flags[12]


def test_unknown_building_raises_even_on_invalid_window_and_state_untouched():
    eng = FogInference()
    eng.infer("a", "building1", 20.0, F_OK, 0.30)
    with pytest.raises(KeyError):
        eng.infer("a", "building9", 20.0, F_OK, 0.30, peak_g=0.3)
    with pytest.raises(KeyError):
        eng.infer("a", "building9", 20.0, F_OK, 0.30)
    r = eng.infer("a", "building1", 20.0, F_OK, 0.30)
    assert r["valid"] and r["stale_count"] == 0 and eng._tracker.history_length("a") == 2


def test_temperature_extrapolation_is_flagged():
    eng = FogInference()
    assert eng.infer("a", "building1", 20.0, F_OK, 0.30)["t_extrapolated"] is False
    assert eng.infer("b", "building1", 45.0, F_OK, 0.30)["t_extrapolated"] is True


def test_reset_one_key_only():
    eng = FogInference()
    for k in ("a", "b"):
        eng.infer(k, "building1", 20.0, F_OK, 0.30)
    eng.reset("a")
    assert eng._tracker.history_length("a") == 0 and eng._tracker.history_length("b") == 1


def test_persistent_drop_reaches_danger_and_invalid_window_keeps_it():
    eng = FogInference()
    for _ in range(14):
        r = eng.infer("a", "building1", 20.0, 6.2, 0.30)             # ratio ≈ 0,91 (d ≈ 9 %)
    assert r["state"] == 2 and r["baseline_state"] == 2
    s = eng.infer("a", "building1", 20.0, 6.9, 12.0)
    assert s["stale"] and s["state"] == 2 and s["proba"] is None


def test_safety_fusion_never_below_baseline():
    eng = FogInference(safety_fusion=True)
    rng = np.random.default_rng(1)
    for i in range(60):
        f = F_OK * (1 - 0.0015 * i) * (1 + 0.02 * rng.standard_normal())
        r = eng.infer("a", "building1", 20.0, f, 0.30)
        assert r["state"] >= r["baseline_state"]


# ------------------------------------------------------------------ 3. choix de conception v1
def test_v1_state_does_not_depend_on_crack_sensor():
    # pannes « drift » / « crack_stuck » du capteur de fissure : non détectables par le Fog, sans effet sur l'état v1
    rng = np.random.default_rng(0)
    f = F_OK * (1 + 0.02 * rng.standard_normal(30))
    a, b = FogInference(), FogInference()
    for i in range(30):
        ra = a.infer("n", "building1", 20.0, f[i], 0.30)
        rb = b.infer("n", "building1", 20.0, f[i], 0.30 + 0.05 * i)   # dérive de 1,5 mm
        assert ra["state"] == rb["state"] and ra["baseline_state"] == rb["baseline_state"]


def test_v1_thresholds_have_no_crack_rule():
    thr = load_thresholds()
    assert thr["window"] == 12 and thr["danger"]["crack_mm_min"] is None
    assert state_from(1.0, 5.0, thr) == 0 and state_from(0.975, 0.3, thr) == 1 and state_from(0.944, 0.3, thr) == 2


def test_thresholds_half_defined_crack_rule_is_rejected(tmp_path):
    thr = load_thresholds()
    thr["danger"] = dict(thr["danger"], crack_mm_min=0.6)
    p = tmp_path / "t.json"
    p.write_text(json.dumps(thr))
    with pytest.raises(ValueError):
        load_thresholds(p)


# ------------------------------------------------------------------ 4. indicateurs multi-échelle
def _seq(n=40, seed=0):
    rng = np.random.default_rng(seed)
    f = np.r_[np.full(n // 2, F_OK), np.linspace(F_OK, 6.3, n - n // 2)] * (1 + 0.01 * rng.standard_normal(n))
    return pd.DataFrame({"seq_id": 1, "bldg": "building1", "ts_ms": np.arange(n) * 600_000, "t_c": 20.0,
                         "f_hz": f, "crack_mm": 0.3})


def test_multiscale_is_causal():
    df = _seq()
    a = MultiScaleTracker(load_default()).run_frame(df, np.ones(len(df), bool))
    df2 = df.copy()
    df2.loc[25:, "f_hz"] = 5.5
    b = MultiScaleTracker(load_default()).run_frame(df2, np.ones(len(df2), bool))
    assert np.allclose(a.iloc[:25].to_numpy(), b.iloc[:25].to_numpy(), equal_nan=True)


def test_multiscale_matches_pandas_rolling_reference():
    df = _seq(seed=3)
    valid = np.ones(len(df), bool)
    valid[[5, 6, 17]] = False
    X = MultiScaleTracker(load_default()).run_frame(df, valid)
    comp = load_default()
    r = pd.Series([comp.ratio(t, f, "building1") for t, f in zip(df["t_c"], df["f_hz"])])[valid]
    for k, col in ((4, "ratio_med4"), (12, "ratio_med12"), (24, "ratio_med24")):
        ref = r.rolling(k, min_periods=1).median()
        assert np.allclose(X.loc[valid, col].to_numpy(), ref.to_numpy())
    assert X.loc[~valid].isna().all().all()
    assert np.allclose(X["ratio_trend"].dropna(), (X["ratio_med4"] - X["ratio_med24"]).dropna())


def test_tracker_unknown_building_leaves_history_untouched():
    t = MultiScaleTracker(load_default())
    t.update("k", "building1", 20.0, F_OK, 0.3)
    with pytest.raises(KeyError):
        t.update("k", "building9", 20.0, F_OK, 0.3)
    assert t.history_length("k") == 1


def test_tracker_rejects_bad_scales():
    for s in ((4, 4, 24), (12, 4, 24), (0, 4, 8), (4, 12)):
        with pytest.raises(ValueError):
            MultiScaleTracker(load_default(), scales=s)


# ------------------------------------------------------------------ 5. format des modèles
def test_shipped_v1_model_uses_frequency_features_only():
    m = DriftModel.load(DEFAULT_MODEL_PATH)
    assert m.features == MULTI and not m.is_legacy and m.version == "fog-0.2.0"
    assert all(f in ALL_FEATURES_V2 for f in m.features) and not any("crack" in f for f in m.features)


def test_model_roundtrip_with_features_and_tau(tmp_path):
    m = DriftModel.load(DEFAULT_MODEL_PATH)
    m2 = DriftModel(m.mean, m.scale, m.coef, m.intercept, m.card, m.features, tau_danger=0.3)
    m3 = DriftModel.load(m2.save(tmp_path / "m.json"))
    assert m3.features == m.features and m3.tau_danger == 0.3
    p = np.array([[0.6, 0.1, 0.3], [0.2, 0.7, 0.1]])
    assert m3.decide(p).tolist() == [2, 1] and m.decide(p).tolist() == [0, 1]


def test_model_rejects_unknown_features_and_bad_tau():
    m = DriftModel.load(DEFAULT_MODEL_PATH)
    with pytest.raises(ValueError):
        DriftModel(m.mean, m.scale, m.coef, m.intercept, features=["x1", "x2", "x3", "x4"])
    with pytest.raises(ValueError):
        DriftModel(m.mean, m.scale, m.coef, m.intercept, features=m.features, tau_danger=1.5)
    with pytest.raises(ValueError):
        DriftModel(m.mean, m.scale, m.coef * np.nan, m.intercept, features=m.features)


def test_legacy_feature_order_is_still_enforced():
    n = len(FEATURES)
    with pytest.raises(ValueError):
        DriftModel(np.zeros(n), np.ones(n), np.zeros((3, n)), np.zeros(3), features=list(reversed(FEATURES)))


# ------------------------------------------------------------------ 6. compensation v1
def test_default_compensation_is_v1_and_coherent():
    c = load_default()
    assert COMP_PATH.name == "compensation_v1.json" and c.card["version"].startswith("fog-0.2.0")
    f_exp, resid = c.compensate(np.float32(20.0), np.float64(6.9), "building1")
    assert math.isclose(resid, 6.9 - f_exp) and math.isclose(c.ratio(20.0, 6.9, "building1"), 6.9 / f_exp)
    assert c.in_range(20.0, "building1") and not c.in_range(45.0, "building1")


def test_compensate_frame_vectorized_equals_scalar():
    c = load_default()
    df = pd.DataFrame({"bldg": ["building1", "building2", "building1"], "t_c": [10.0, 25.0, 30.0],
                       "f_hz": [6.9, 9.0, 6.5]})
    out = c.compensate_frame(df)
    for i, r in df.iterrows():
        fe, rs = c.compensate(r.t_c, r.f_hz, r.bldg)
        assert math.isclose(out.loc[i, "f_exp_hz"], fe) and math.isclose(out.loc[i, "resid_hz"], rs)


def test_absurd_temperature_gives_error_not_negative_ratio():
    c = TemperatureCompensator({"b": LinearCoef(-0.5, 10.0, 100, 0.5, 0.0, 15.0)})
    assert c.ratio(10.0, 5.0, "b") > 0
    with pytest.raises(ValueError):
        c.ratio(25.0, 5.0, "b")                                       # f attendue = -2,5 Hz


def test_model_with_non_finite_coefficients_is_rejected():
    with pytest.raises(ValueError):
        TemperatureCompensator({"b": LinearCoef(float("nan"), 7.0, 100, 0.5, 0.0, 30.0)})


# ------------------------------------------------------------------ 7. intégration sur données v1 (train+val)
def test_streaming_infer_equals_offline_pipeline_on_v1(v1_tv):
    df = v1_tv
    eng = FogInference()
    model = DriftModel.load(DEFAULT_MODEL_PATH)
    X = MultiScaleTracker(load_default()).run_frame(df, df["usable"].to_numpy())
    base = BaselineDetector(load_default(), load_thresholds()).run_frame(df, df["usable"].to_numpy())
    got, got_b, exp = np.zeros(len(df), int), np.zeros(len(df), int), np.zeros(len(df), int)
    for sid, g in df.groupby("seq_id", sort=False):
        last = 0
        for r in g.sort_values("ts_ms").itertuples():
            o = eng.infer(int(r.seq_id), r.bldg, r.t_c, r.f_hz, r.crack_mm, rms_g=r.rms_g, peak_g=r.peak_g, crest=r.crest)
            got[r.Index], got_b[r.Index] = o["state"], o["baseline_state"]
            assert o["valid"] == bool(r.usable)
            if r.usable:
                last = int(model.predict(X.loc[r.Index, MULTI].to_numpy()))
            exp[r.Index] = last
    np.testing.assert_array_equal(got, exp)
    np.testing.assert_array_equal(got_b, base)


def test_shipped_v1_model_floor_on_val(v1_tv):
    """Garde-fou de non-régression sur VAL (mesuré au 4 déc. : F1 0,843 ; Danger manqué 0,118)."""
    df = v1_tv
    va = (df["split"] == "val").to_numpy() & df["usable"].to_numpy()
    X = MultiScaleTracker(load_default()).run_frame(df, df["usable"].to_numpy())
    m = evaluate_states(df["state_label"].to_numpy()[va], DriftModel.load().predict(X.loc[va, MULTI].to_numpy()))
    assert m["f1_macro"] >= 0.80 and m["danger_missed_rate"] <= 0.20 and m["danger_as_normal_rate"] == 0.0
    assert m["false_alarm_rate"] <= 0.10


def test_module_level_infer_uses_v1_engine():
    inf_mod.reset_default()
    r = infer({"node_id": "esp32-b1", "bldg": "building1", "t_c": 20.0, "f_hz": F_OK, "crack_mm": 0.3, "ts_ms": 1})
    assert r["model_version"] == "fog-0.2.0" and r["source"] == "advanced" and len(r["proba"]) == 3
    for k in ("stale_count", "warmup", "t_extrapolated", "bldg", "ts"):
        assert k in r
    inf_mod.reset_default()
