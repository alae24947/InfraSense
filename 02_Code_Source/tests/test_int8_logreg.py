"""Tests de la quantification int8 (MAR-4/5) : exactitude, parité avec le code C, robustesse."""
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.anomaly_detection.advanced import V0_MODEL_PATH, DriftModel  # noqa: E402
from fog.anomaly_detection.features import FEATURES, FeatureTracker  # noqa: E402
from fog.temperature_compensation import V0_MODEL_PATH as COMP_V0_PATH, TemperatureCompensator  # noqa: E402


def load_default():
    """Ce fichier valide les artefacts v0 : compensation v0 explicite (le défaut du Fog est v1 depuis J2)."""
    return TemperatureCompensator.load(COMP_V0_PATH)
from ia.evaluation.fog_metrics import evaluate_states  # noqa: E402
from ia.quantization.int8_logreg import (Int8DriftModel, float32_bytes, float64_bytes,  # noqa: E402
                                         predict_float32, predict_w8_float_activations)

DATA = ROOT / "04_Donnees" / "dataset_v0.csv"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
N = len(FEATURES)


def synthetic_model(seed=0):
    rng = np.random.default_rng(seed)
    return DriftModel(mean=rng.normal(size=N), scale=rng.uniform(0.5, 2.0, size=N),
                      coef=rng.normal(scale=2.0, size=(3, N)), intercept=rng.normal(size=3))


def synthetic_X(model, n=500, seed=1):
    rng = np.random.default_rng(seed)
    return model.mean + model.scale * rng.normal(size=(n, N))


def test_weights_are_int8_in_range_and_dequantization_error_is_small():
    m = synthetic_model()
    q = Int8DriftModel.from_float(m, synthetic_X(m))
    assert q.w_q.dtype == np.int8 and int(np.abs(q.w_q.astype(int)).max()) <= 127
    err = np.abs(q.w_q.astype(np.float64) * q.w_scale[:, None] - m.coef)
    assert (err <= q.w_scale[:, None] / 2 + 1e-6).all()        # erreur d'arrondi <= demi-pas


def test_quantized_agrees_with_float_on_synthetic_data():
    m = synthetic_model()
    X = synthetic_X(m, n=2000)
    q = Int8DriftModel.from_float(m, X)
    assert np.mean(q.predict(X) == m.predict(X)) >= 0.97
    assert np.mean(predict_w8_float_activations(q, X) == m.predict(X)) >= 0.97
    assert np.mean(predict_float32(m, X) == m.predict(X)) >= 0.999


def test_size_is_smaller_after_each_compression_step():
    m = synthetic_model()
    q = Int8DriftModel.from_float(m, synthetic_X(m))
    assert q.param_bytes() < float32_bytes(m) < float64_bytes(m)


def test_probabilities_sum_to_one():
    m = synthetic_model()
    X = synthetic_X(m, n=50)
    p = Int8DriftModel.from_float(m, X).predict_proba(X)
    np.testing.assert_allclose(p.sum(axis=1), 1.0, atol=1e-9)


def test_huge_inputs_are_clipped_not_overflowing():
    m = synthetic_model()
    q = Int8DriftModel.from_float(m, synthetic_X(m))
    X = np.full((1, N), 1e6)
    assert np.abs(q.quantize_inputs(X)).max() == 127
    assert q.n_clipped(X) == N
    assert np.isfinite(q.logits(X)).all()


@pytest.mark.parametrize("bad", [np.nan, np.inf])
def test_non_finite_inputs_are_rejected(bad):
    m = synthetic_model()
    q = Int8DriftModel.from_float(m, synthetic_X(m))
    X = synthetic_X(m, n=3)
    X[1, 2] = bad
    with pytest.raises(ValueError):
        q.predict(X)
    with pytest.raises(ValueError):
        Int8DriftModel.from_float(m, X)


def test_bad_shapes_and_degenerate_calibration_are_rejected():
    m = synthetic_model()
    q = Int8DriftModel.from_float(m, synthetic_X(m))
    with pytest.raises(ValueError):
        q.predict(np.zeros((2, N + 1)))
    with pytest.raises(ValueError):
        Int8DriftModel.from_float(m, np.tile(m.mean, (10, 1)))   # z = 0 partout
    with pytest.raises(ValueError):
        Int8DriftModel(q.mean, q.scale, q.w_q, q.w_scale * 0, q.bias, q.x_scale)


def test_header_has_expected_markers():
    m = synthetic_model()
    h = Int8DriftModel.from_float(m, synthetic_X(m)).to_c("edge_drift", "test")
    for s in ("#ifndef EDGE_DRIFT_Q8_MODEL_H", "int8_t EDGE_DRIFT_W[3][5]", "edge_drift_predict",
              "x[0] = ratio_med", "x[4] = crack_rise"):
        assert s in h


def _run_c(tmp_path, q, X):
    (tmp_path / "model.h").write_text(q.to_c("edge_drift", "test"), encoding="utf-8")
    (tmp_path / "main.c").write_text(
        '#include <stdio.h>\n#include "model.h"\n'
        "int main(void){float x[5];float l[3];\n"
        'while(scanf("%f %f %f %f %f",&x[0],&x[1],&x[2],&x[3],&x[4])==5){'
        "int c=edge_drift_predict(x,l);"
        'printf("%d %.9g %.9g %.9g\\n",c,l[0],l[1],l[2]);}return 0;}\n')
    exe = tmp_path / "t"
    subprocess.run([CC, "-O1", "-o", str(exe), str(tmp_path / "main.c"), "-lm"], check=True)
    stdin = "\n".join(" ".join(f"{float(v):.9g}" for v in row) for row in X.astype(np.float32))
    out = subprocess.run([str(exe)], input=stdin, capture_output=True, text=True, check=True).stdout.split("\n")
    return np.array([[float(v) for v in line.split()] for line in out if line.strip()])


@pytest.mark.skipif(CC is None, reason="aucun compilateur C (cc/gcc/clang)")
def test_c_code_matches_python_emulation(tmp_path):
    m = synthetic_model()
    X = synthetic_X(m, n=1500)
    X = np.vstack([X, np.full((1, N), 1e6), np.full((1, N), -1e6)])  # extrêmes : saturation
    q = Int8DriftModel.from_float(m, X[:1500])
    got = _run_c(tmp_path, q, X)
    assert len(got) == len(X)
    np.testing.assert_array_equal(got[:, 0].astype(int), q.predict(X))
    np.testing.assert_allclose(got[:, 1:], q.logits(X), rtol=1e-5, atol=1e-4)


@pytest.mark.skipif(CC is None, reason="aucun compilateur C (cc/gcc/clang)")
def test_real_data_float_vs_int8_vs_c(tmp_path):
    """Données réelles (train+val) : perte mesurée faible, et le C == l'émulation Python."""
    df = pd.read_csv(DATA)
    df = df[df["split"].isin(["train", "val"])].reset_index(drop=True)   # le test n'est jamais lu
    valid = (~df["regime"].isin(["shock", "sensor_fault"])).to_numpy()
    X = FeatureTracker(load_default()).run_frame(df, valid)
    ref = DriftModel.load(V0_MODEL_PATH)
    tr = (df["split"] == "train").to_numpy() & valid
    va = (df["split"] == "val").to_numpy() & valid
    q = Int8DriftModel.from_float(ref, X[tr])
    assert q.n_clipped(X[valid]) == 0
    assert np.mean(q.predict(X[valid]) == ref.predict(X[valid])) >= 0.98
    y = df["state_label"].to_numpy()
    f1_ref = evaluate_states(y[va], ref.predict(X[va]))["f1_macro"]
    f1_q = evaluate_states(y[va], q.predict(X[va]))["f1_macro"]
    assert f1_ref - f1_q <= 0.03
    got = _run_c(tmp_path, q, X[valid])
    np.testing.assert_array_equal(got[:, 0].astype(int), q.predict(X[valid]))
