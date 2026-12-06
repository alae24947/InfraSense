import numpy as np
import pandas as pd

from ia.evaluation.study_window_k import (N_FOLDS, assign_folds, causal_median, detection_delay,
                                          states_from_ratio)


def _frame():
    rows = []
    for sid, dmg in [(1, 0), (2, 0), (3, 1), (4, 1), (5, 0), (6, 1), (7, 0), (8, 1), (9, 0), (10, 1), (11, 1), (12, 0)]:
        for i in range(10):
            rows.append({"seq_id": sid, "state_label": 1 if (dmg and i >= 5) else 0})
    return pd.DataFrame(rows)


def test_each_sequence_is_in_exactly_one_fold_and_damage_is_spread():
    df = _frame()
    folds = assign_folds(df, N_FOLDS)
    assert set(folds) == set(df["seq_id"])
    dmg_folds = {folds[s] for s in (3, 4, 6, 8, 10)}
    assert len(dmg_folds) == N_FOLDS                      # 5 séquences à dommage -> 5 plis distincts


def test_causal_median_future_never_changes_past():
    df = pd.DataFrame({"seq_id": [1] * 8})
    v = np.array([1.0, 1.1, 0.9, 1.0, 1.05, 0.95, 1.0, 1.0])
    ok = np.ones(8, bool)
    a = causal_median(df, v, ok, 4)
    v2 = v.copy(); v2[6:] = 50.0
    b = causal_median(df, v2, ok, 4)
    assert np.allclose(a[:6], b[:6])


def test_causal_median_ignores_unusable_and_does_not_mix_sequences():
    df = pd.DataFrame({"seq_id": [1, 1, 1, 2, 2]})
    v = np.array([1.0, 9.0, 1.0, 5.0, 5.0])
    ok = np.array([True, False, True, True, True])
    out = causal_median(df, v, ok, 3)
    assert out[2] == 1.0 and out[3] == 5.0               # 9.0 ignoré ; séquence 2 indépendante


def test_states_from_ratio_boundaries():
    r = np.array([1.0, 0.981, 0.98, 0.941, 0.94, 0.5])
    assert states_from_ratio(r).tolist() == [0, 0, 1, 1, 2, 2]


def test_delay_ignores_alarms_before_true_onset():
    df = pd.DataFrame({"seq_id": [1] * 6, "state_label": [0, 0, 0, 1, 1, 1]})
    pred = np.array([1, 0, 0, 0, 1, 1])                   # fausse alarme à 0, vraie détection à 4
    usable = np.ones(6, bool)
    assert detection_delay(df, pred, usable, 1) == [1.0]  # 4 - 3, et non 0 - 3
