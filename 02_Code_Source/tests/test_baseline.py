"""Tests de la baseline Fog (MAR-6) et des métriques."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.anomaly_detection.baseline import V0_THRESHOLDS_PATH, BaselineDetector, load_thresholds, state_from  # noqa: E402
from fog.temperature_compensation import V0_MODEL_PATH as COMP_V0_PATH, TemperatureCompensator  # noqa: E402


def load_default():
    """Ce fichier valide les artefacts v0 : compensation v0 explicite (le défaut du Fog est v1 depuis J2)."""
    return TemperatureCompensator.load(COMP_V0_PATH)
from ia.evaluation.fog_metrics import evaluate_states  # noqa: E402

DATA = ROOT / "04_Donnees" / "dataset_v0.csv"
THR = load_thresholds(V0_THRESHOLDS_PATH)   # seuils v0 (avec règle crack_mm)


def test_thresholds_are_marked_provisional():
    assert THR["status"] == "provisoire"
    assert THR["window"] >= 1


def test_thresholds_inconsistent_are_rejected(tmp_path):
    bad = dict(THR)
    bad["danger"] = {"ratio_max": 0.99, "crack_mm_min": 0.65}  # danger plus permissif que surveillance
    p = tmp_path / "t.json"
    p.write_text(json.dumps(bad))
    with pytest.raises(ValueError):
        load_thresholds(p)


@pytest.mark.parametrize("ratio,crack,expected", [
    (1.00, 0.30, 0), (0.99, 0.36, 0),
    (0.97, 0.30, 1), (1.00, 0.40, 1), (0.98, 0.30, 1),   # bords inclus (<=, >=)
    (0.93, 0.30, 2), (1.00, 0.70, 2), (0.94, 0.30, 2),
])
def test_state_rule(ratio, crack, expected):
    assert state_from(ratio, crack, THR) == expected


def make_det():
    return BaselineDetector(load_default(), THR)


def f_for(det, bldg, t, ratio):
    return det.comp.compensate(t, 0.0, bldg)[0] * ratio


def test_single_outlier_does_not_trigger_alarm_thanks_to_median():
    det = make_det()
    states = [det.update("s", "building1", 20.0, f_for(det, "building1", 20.0, 1.0), 0.3) for _ in range(5)]
    assert states == [0] * 5
    assert det.update("s", "building1", 20.0, f_for(det, "building1", 20.0, 0.90), 0.3) == 0


def test_persistent_drop_triggers_surveillance_then_danger():
    det = make_det()
    for _ in range(6):
        s = det.update("s", "building1", 20.0, f_for(det, "building1", 20.0, 0.96), 0.3)
    assert s == 1
    for _ in range(6):
        s = det.update("s", "building1", 20.0, f_for(det, "building1", 20.0, 0.90), 0.3)
    assert s == 2


def test_invalid_window_returns_last_valid_state_and_not_stored():
    det = make_det()
    for _ in range(6):
        det.update("s", "building1", 20.0, f_for(det, "building1", 20.0, 0.96), 0.3)
    n_before = len(det._hist["s"])
    assert det.update("s", "building1", float("nan"), float("nan"), 12.0, valid=False) == 1
    assert len(det._hist["s"]) == n_before


def test_invalid_window_at_start_returns_zero():
    assert make_det().update("new", "building1", 20.0, 6.8, 0.0, valid=False) == 0


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_non_finite_valid_input_is_rejected(bad):
    det = make_det()
    with pytest.raises(ValueError):
        det.update("s", "building1", 20.0, bad, 0.3)
    with pytest.raises(ValueError):
        det.update("s", "building1", 20.0, 6.8, bad)


def test_unknown_building_is_rejected():
    with pytest.raises(KeyError):
        make_det().update("s", "building9", 20.0, 6.8, 0.3)


def test_sequences_do_not_share_history():
    det = make_det()
    for _ in range(6):
        det.update("a", "building1", 20.0, f_for(det, "building1", 20.0, 0.90), 0.3)
    assert det.update("b", "building1", 20.0, f_for(det, "building1", 20.0, 1.0), 0.3) == 0


def test_metrics_perfect_and_shapes():
    y = np.array([0, 0, 1, 2, 2, 1])
    r = evaluate_states(y, y)
    assert r["f1_macro"] == 1.0 and r["false_alarm_rate"] == 0.0 and r["danger_missed_rate"] == 0.0
    assert np.array(r["confusion_matrix_rows_true_cols_pred"]).shape == (3, 3)


def test_metrics_false_alarm_and_missed_danger():
    r = evaluate_states([0, 0, 0, 0, 2, 2], [0, 1, 0, 0, 1, 0])
    assert r["false_alarm_rate"] == 0.25
    assert r["danger_missed_rate"] == 1.0 and r["danger_as_normal_rate"] == 0.5


@pytest.mark.parametrize("yt,yp", [([0, 1], [0]), ([], []), ([0, 3], [0, 1])])
def test_metrics_reject_bad_inputs(yt, yp):
    with pytest.raises(ValueError):
        evaluate_states(yt, yp)


def test_run_frame_length_mismatch():
    df = pd.DataFrame({"seq_id": [0], "ts_ms": [0], "bldg": ["building1"], "t_c": [20.0], "f_hz": [6.8], "crack_mm": [0.3]})
    with pytest.raises(ValueError):
        make_det().run_frame(df, [True, True])


def test_integration_real_data_train_val_only_floor():
    """Plancher de non-régression (pas une preuve de performance) : la baseline reste raisonnable."""
    df = pd.read_csv(DATA)
    df = df[df["split"].isin(["train", "val"])].reset_index(drop=True)
    valid = ~df["regime"].isin(["shock", "sensor_fault"])
    pred = make_det().run_frame(df, valid.to_numpy())
    m = (df["split"] == "val") & valid
    r = evaluate_states(df.loc[m, "state_label"], pred[m.to_numpy()])
    assert r["f1_macro"] >= 0.75
    assert r["false_alarm_rate"] <= 0.10