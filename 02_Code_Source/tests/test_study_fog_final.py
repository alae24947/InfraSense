import numpy as np
import pandas as pd

from ia.evaluation.study_fog_final import MULTI_COLS, multiscale_features, tune_thresholds


def _df(n=30):
    df = pd.DataFrame({"seq_id": [1] * n, "f_hz": np.linspace(7.0, 6.2, n)})
    df["usable"] = True
    return df


def test_multiscale_is_causal():
    df = _df()
    fe = np.full(len(df), 7.0)
    a = multiscale_features(df, fe)
    df2 = df.copy()
    df2.loc[20:, "f_hz"] = 1.0
    b = multiscale_features(df2, fe)
    assert np.allclose(a.iloc[:20].to_numpy(), b.iloc[:20].to_numpy(), equal_nan=True)
    assert list(a.columns) == MULTI_COLS


def test_trend_is_negative_when_frequency_is_falling():
    out = multiscale_features(_df(), np.full(30, 7.0))
    assert out["ratio_trend"].iloc[-1] < 0          # médiane courte < médiane longue quand ça baisse


def test_tune_thresholds_recovers_a_clean_separation():
    r = np.array([1.00] * 20 + [0.97] * 20 + [0.90] * 20)
    y = np.array([0] * 20 + [1] * 20 + [2] * 20)
    s, d = tune_thresholds(r, y)
    assert 0.97 <= s < 1.0 and 0.90 <= d < 0.97
    pred = np.where(r <= d, 2, np.where(r <= s, 1, 0))
    assert (pred == y).all()                      # séparation parfaite retrouvée
