import numpy as np
import pandas as pd

from ia.evaluation.study_fog_models import build_features


def _df(usable=None):
    n = 8
    df = pd.DataFrame({
        "seq_id": [1] * n,
        "f_hz": [7.0, 7.0, 6.8, 6.8, 6.6, 6.6, 6.4, 6.4],
        "crack_mm": [0.30, 0.31, 0.33, 0.35, 0.40, 0.45, 0.50, 0.60],
    })
    df["usable"] = True if usable is None else usable
    return df


def test_features_are_causal_future_never_changes_past():
    df = _df()
    f_exp = np.full(len(df), 7.0)
    a = build_features(df, f_exp, k=4)
    df2 = df.copy()
    df2.loc[6:, "f_hz"] = 1.0
    df2.loc[6:, "crack_mm"] = 9.0
    b = build_features(df2, f_exp, k=4)
    assert np.allclose(a.iloc[:6].to_numpy(), b.iloc[:6].to_numpy(), equal_nan=True)


def test_unusable_rows_are_nan_and_do_not_enter_the_history():
    usable = [True, True, False, True, True, True, True, True]
    df = _df(usable)
    df.loc[2, ["f_hz", "crack_mm"]] = [99.0, 99.0]       # fenêtre en panne : ne doit rien contaminer
    X = build_features(df, np.full(len(df), 7.0), k=4)
    assert X.iloc[2].isna().all()
    assert X["ratio_med"].dropna().max() <= 1.0 + 1e-9
    assert X["crack_med"].dropna().max() < 1.0


def test_ratio_and_rise_values():
    df = _df()
    X = build_features(df, np.full(len(df), 7.0), k=3)
    assert np.isclose(X.loc[2, "ratio_cur"], 6.8 / 7.0)
    assert np.isclose(X.loc[2, "ratio_med"], np.median([1.0, 1.0, 6.8 / 7.0]))
    assert np.isclose(X.loc[3, "crack_rise"], 0.35 - 0.31)   # courant - plus ancien de l'historique (k=3)
