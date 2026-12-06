"""Tests de l'interface infer() du Fog (MAR-7) : cohérence avec l'évaluation hors ligne."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.anomaly_detection import FogInference, infer  # noqa: E402
from fog.anomaly_detection import inference as inf_mod  # noqa: E402
from fog.anomaly_detection.advanced import V0_MODEL_PATH, DriftModel  # noqa: E402
from fog.anomaly_detection.baseline import V0_THRESHOLDS_PATH, load_thresholds  # noqa: E402
from fog.anomaly_detection.baseline import BaselineDetector  # noqa: E402
from fog.anomaly_detection.features import FeatureTracker  # noqa: E402
from fog.anomaly_detection.inference import check_validity  # noqa: E402
from fog.temperature_compensation import V0_MODEL_PATH as COMP_V0_PATH, TemperatureCompensator  # noqa: E402


def load_default():
    """Ce fichier valide les artefacts v0 : compensation v0 explicite (le défaut du Fog est v1 depuis J2)."""
    return TemperatureCompensator.load(COMP_V0_PATH)

DATA = ROOT / "04_Donnees" / "dataset_v0.csv"
INVALID = ["shock", "sensor_fault"]


@pytest.fixture(scope="module")
def tv():
    df = pd.read_csv(DATA)
    return df[df["split"].isin(["train", "val"])].reset_index(drop=True)  # le test n'est jamais lu


def stream(df, engine):
    """Rejoue df message par message (ordre temporel dans chaque séquence)."""
    out = [None] * len(df)
    for _, g in df.groupby("seq_id", sort=False):
        for idx, r in g.sort_values("ts_ms").iterrows():
            out[idx] = engine.infer(int(r["seq_id"]), r["bldg"], r["t_c"], r["f_hz"], r["crack_mm"],
                                    rms_g=r["rms_g"], peak_g=r["peak_g"], crest=r["crest"])
    return out


def test_validity_rules_match_dataset_regimes(tv):
    """Les règles physiques retrouvent exactement les régimes choc / panne (train+val)."""
    for _, r in tv.iterrows():
        reason = check_validity(r["t_c"], r["f_hz"], r["crack_mm"], r["rms_g"], r["peak_g"], r["crest"])
        if r["regime"] in INVALID:
            assert reason == r["regime"], (r["seq_id"], r["ts_ms"], r["regime"], reason)
        else:
            assert reason is None, (r["seq_id"], r["ts_ms"], r["regime"], reason)


def test_streaming_infer_equals_offline_pipeline(tv):
    """infer() message par message == pipeline hors ligne (FeatureTracker + modèle + baseline), artefacts v0."""
    eng = FogInference(compensator=load_default(), model=DriftModel.load(V0_MODEL_PATH),
                       thresholds=load_thresholds(V0_THRESHOLDS_PATH))
    res = stream(tv, eng)
    valid = (~tv["regime"].isin(INVALID)).to_numpy()
    comp = load_default()
    X = FeatureTracker(comp).run_frame(tv, valid)
    model = DriftModel.load(V0_MODEL_PATH)
    base = BaselineDetector(comp, load_thresholds(V0_THRESHOLDS_PATH)).run_frame(tv, valid)
    exp = np.zeros(len(tv), dtype=int)
    exp[valid] = model.predict(X[valid])
    got = np.array([r["state"] for r in res])
    for _, g in tv.groupby("seq_id", sort=False):       # lignes non valides : dernier état connu
        last = 0
        for i in g.sort_values("ts_ms").index:
            if valid[i]:
                last = exp[i]
            else:
                exp[i] = last
    np.testing.assert_array_equal(got, exp)
    np.testing.assert_array_equal(np.array([r["baseline_state"] for r in res]), base)
    assert all(r["stale"] == (not v) for r, v in zip(res, valid))


def test_invalid_window_keeps_last_state_and_does_not_change_history():
    eng = FogInference()
    for _ in range(8):                                  # fréquence très basse et persistante -> Danger
        r = eng.infer("a", "building1", 20.0, 6.2, 0.30)
    assert r["state"] == 2 and r["valid"] and not r["stale"]
    s = eng.infer("a", "building1", 20.0, 6.9, 12.0)    # crack=12 : panne capteur
    assert s["valid"] is False and s["invalid_reason"] == "sensor_fault"
    assert s["stale"] and s["state"] == 2 and s["ratio"] is None and s["proba"] is None


def test_invalid_window_at_start_returns_normal():
    s = FogInference().infer("a", "building1", 20.0, 6.9, 0.30, peak_g=0.2)
    assert s["invalid_reason"] == "shock" and s["state"] == 0 and s["stale"]


def test_non_finite_input_is_invalid_not_a_crash():
    s = FogInference().infer("a", "building1", float("nan"), 6.9, 0.30)
    assert s["invalid_reason"] == "non_finite" and s["stale"]


def test_edge_flags_add_invalidity():
    eng = FogInference()
    assert eng.infer("a", "building1", 20.0, 6.9, 0.30, fault=True)["invalid_reason"] == "sensor_fault"
    assert eng.infer("b", "building1", 20.0, 6.9, 0.30, shock=True)["invalid_reason"] == "shock"


def test_unknown_building_raises_and_state_is_untouched():
    eng = FogInference()
    eng.infer("a", "building1", 20.0, 6.9, 0.30)
    with pytest.raises(KeyError):
        eng.infer("a", "building9", 20.0, 6.9, 0.30)
    r = eng.infer("a", "building1", 20.0, 6.9, 0.30)
    assert r["valid"] and r["state"] == 0


def test_keys_have_independent_histories():
    eng = FogInference()
    for _ in range(8):
        eng.infer("bad", "building1", 20.0, 6.2, 0.30)
    r = eng.infer("good", "building1", 20.0, 6.9, 0.30)
    assert r["state"] == 0


def test_fallback_to_baseline_without_model():
    eng = FogInference(model=None)
    r = eng.infer("a", "building1", 20.0, 6.9, 0.30)
    assert r["source"] == "baseline" and r["proba"] is None and r["model_version"] == "baseline"


def test_proba_sums_to_one_and_fields_present():
    r = FogInference().infer("a", "building1", 20.0, 6.9, 0.30)
    assert abs(sum(r["proba"]) - 1.0) < 1e-9
    for k in ("key", "valid", "invalid_reason", "stale", "state", "state_name", "source",
              "baseline_state", "ratio", "ratio_med", "proba", "model_version"):
        assert k in r


def test_module_level_infer_with_message_dict():
    inf_mod.reset_default()
    msg = {"node_id": "esp32-b1", "bldg": "building1", "t_c": 20.0, "f_hz": 6.9, "crack_mm": 0.3,
           "rms_g": 0.004, "peak_g": 0.018, "crest": 4.5, "ts_ms": 1790000000000}
    r = infer(msg)
    assert r["key"] == "esp32-b1" and r["ts"] == 1790000000000 and r["valid"]
    with pytest.raises(KeyError):
        infer({"bldg": "building1", "t_c": 20.0})
    inf_mod.reset_default()
