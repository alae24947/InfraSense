"""Tests du modèle avancé de dérive (MAR-7) : indicateurs causaux, modèle JSON, parité scikit-learn."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.anomaly_detection.advanced import V0_MODEL_PATH as DEFAULT_MODEL_PATH, DriftModel  # noqa: E402  (modèle v0)
from fog.anomaly_detection.baseline import V0_THRESHOLDS_PATH, load_thresholds  # noqa: E402
from fog.anomaly_detection.baseline import BaselineDetector  # noqa: E402
from fog.anomaly_detection.features import FEATURES, FeatureTracker  # noqa: E402
from fog.temperature_compensation import V0_MODEL_PATH as COMP_V0_PATH, TemperatureCompensator  # noqa: E402


def load_default():
    """Ce fichier valide les artefacts v0 : compensation v0 explicite (le défaut du Fog est v1 depuis J2)."""
    return TemperatureCompensator.load(COMP_V0_PATH)
from ia.evaluation.fog_metrics import evaluate_states  # noqa: E402

DATA = ROOT / "04_Donnees" / "dataset_v0.csv"


def tracker(window=6):
    return FeatureTracker(load_default(), window)


def f_for(tr, bldg, t, ratio):
    return tr.comp.compensate(t, 0.0, bldg)[0] * ratio


def test_features_values_on_known_input():
    tr = tracker()
    x = tr.update("s", "building1", 20.0, f_for(tr, "building1", 20.0, 1.00), 0.30)
    assert x.shape == (len(FEATURES),)
    assert x[0] == pytest.approx(1.0) and x[1] == pytest.approx(1.0)
    assert x[2] == 0.30 and x[3] == 0.30 and x[4] == 0.0       # un seul point : pas de tendance
    x = tr.update("s", "building1", 20.0, f_for(tr, "building1", 20.0, 0.90), 0.50)
    assert x[1] == pytest.approx(0.90) and x[0] == pytest.approx(0.95)   # médiane de 1.0 et 0.9
    assert x[4] == pytest.approx(0.20)                                   # 0.50 - 0.30


def test_history_is_limited_to_window():
    tr = tracker(window=3)
    for k in range(10):
        x = tr.update("s", "building1", 20.0, f_for(tr, "building1", 20.0, 1.0), 0.1 * k)
    assert x[4] == pytest.approx(0.9 - 0.7)  # plus ancien crack de l'historique = 0.7


def test_sequences_do_not_share_history():
    tr = tracker()
    for _ in range(6):
        tr.update("a", "building1", 20.0, f_for(tr, "building1", 20.0, 0.90), 0.3)
    x = tr.update("b", "building1", 20.0, f_for(tr, "building1", 20.0, 1.0), 0.3)
    assert x[0] == pytest.approx(1.0)


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_features_reject_non_finite(bad):
    tr = tracker()
    with pytest.raises(ValueError):
        tr.update("s", "building1", 20.0, bad, 0.3)
    with pytest.raises(ValueError):
        tr.update("s", "building1", 20.0, 6.8, bad)


def test_features_causality_future_never_changes_past():
    df = pd.read_csv(DATA)
    df = df[df["seq_id"] == 2].reset_index(drop=True)          # séquence de fissuration
    valid = np.ones(len(df), dtype=bool)
    X1 = FeatureTracker(load_default()).run_frame(df, valid)
    df2 = df.copy()
    df2.loc[30:, "f_hz"] = 1.0                                  # on falsifie le futur
    X2 = FeatureTracker(load_default()).run_frame(df2, valid)
    assert np.allclose(X1[:30], X2[:30])
    assert not np.allclose(X1[30:], X2[30:])


def test_run_frame_marks_invalid_rows_as_nan():
    df = pd.read_csv(DATA)
    df = df[df["seq_id"] == 3].reset_index(drop=True)
    valid = (~df["regime"].isin(["shock", "sensor_fault"])).to_numpy()
    X = FeatureTracker(load_default()).run_frame(df, valid)
    assert np.isnan(X[~valid]).all() and np.isfinite(X[valid]).all()
    assert (~valid).sum() > 0


def fake_pipeline(seed=0):
    rng = np.random.default_rng(seed)
    X = rng.normal(size=(300, len(FEATURES)))
    y = np.digitize(X[:, 0] + 0.3 * rng.normal(size=300), [-0.5, 0.5])
    return make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)).fit(X, y), X


def test_numpy_model_matches_sklearn_probabilities():
    pipe, X = fake_pipeline()
    m = DriftModel.from_sklearn(pipe)
    assert np.allclose(m.predict_proba(X), pipe.predict_proba(X), atol=1e-9)
    assert (m.predict(X) == pipe.predict(X)).all()


def test_probabilities_sum_to_one_and_single_row():
    pipe, X = fake_pipeline()
    m = DriftModel.from_sklearn(pipe)
    p = m.predict_proba(X)
    assert p.shape == (300, 3) and np.allclose(p.sum(axis=1), 1.0) and (p >= 0).all()
    assert m.predict_proba(X[0]).shape == (3,)


def test_save_load_roundtrip(tmp_path):
    pipe, X = fake_pipeline()
    m = DriftModel.from_sklearn(pipe, {"name": "t"})
    m2 = DriftModel.load(m.save(tmp_path / "m.json"))
    assert np.allclose(m.predict_proba(X), m2.predict_proba(X)) and m2.card == {"name": "t"}


@pytest.mark.parametrize("X", [np.full(len(FEATURES), np.nan), np.full(len(FEATURES), np.inf), np.zeros(4), np.zeros((2, 6))])
def test_model_rejects_bad_inputs(X):
    pipe, _ = fake_pipeline()
    with pytest.raises(ValueError):
        DriftModel.from_sklearn(pipe).predict_proba(X)


def test_load_rejects_wrong_feature_order(tmp_path):
    pipe, _ = fake_pipeline()
    d = DriftModel.from_sklearn(pipe).to_dict()
    d["features"] = list(reversed(FEATURES))
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(d))
    with pytest.raises(ValueError):
        DriftModel.load(p)


def test_from_sklearn_rejects_wrong_classes():
    X = np.random.default_rng(0).normal(size=(60, len(FEATURES)))
    y = np.array([0, 1] * 30)  # seulement 2 classes
    pipe = make_pipeline(StandardScaler(), LogisticRegression()).fit(X, y)
    with pytest.raises(ValueError):
        DriftModel.from_sklearn(pipe)


def test_shipped_model_not_worse_than_baseline_on_val():
    """Plancher de non-régression (train_fog_drift.py doit avoir été lancé). Pas une preuve de performance."""
    df = pd.read_csv(DATA)
    df = df[df["split"].isin(["train", "val"])].reset_index(drop=True)
    valid = (~df["regime"].isin(["shock", "sensor_fault"])).to_numpy()
    comp = load_default()
    X = FeatureTracker(comp).run_frame(df, valid)
    base = BaselineDetector(comp, load_thresholds(V0_THRESHOLDS_PATH)).run_frame(df, valid)
    va = (df["split"] == "val").to_numpy() & valid
    y = df["state_label"].to_numpy()[va]
    adv = evaluate_states(y, DriftModel.load(DEFAULT_MODEL_PATH).predict(X[va]))
    ref = evaluate_states(y, base[va])
    assert adv["danger_as_normal_rate"] == 0.0
    assert adv["danger_missed_rate"] <= ref["danger_missed_rate"]
    assert adv["false_alarm_rate"] <= 0.05