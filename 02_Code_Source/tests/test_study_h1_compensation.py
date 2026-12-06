import numpy as np
import pandas as pd

from ia.evaluation.study_h1_compensation import MIN_NORMAL_ROWS, per_sequence_false_alarm


def _frame():
    rows = []
    for sid in (1, 2, 3):
        for i in range(12):
            rows.append({"seq_id": sid, "state_label": 0})
    rows += [{"seq_id": 4, "state_label": 0}] * 3          # trop court : ignoré
    return pd.DataFrame(rows)


def test_false_alarm_rate_per_sequence_counts_only_normal_valid_rows():
    df = _frame()
    pred = np.zeros(len(df))
    pred[:3] = 1                                            # 3 alarmes sur 12 lignes de la séquence 1
    pred[12:14] = 2                                         # 2 alarmes sur 12 lignes de la séquence 2
    valid = np.ones(len(df), bool)
    out = per_sequence_false_alarm(df, pred, valid)
    assert np.isclose(out.loc[1], 3 / 12) and np.isclose(out.loc[2], 2 / 12) and out.loc[3] == 0
    assert 4 not in out.index                               # moins de MIN_NORMAL_ROWS lignes


def test_unusable_and_nan_rows_are_excluded():
    df = _frame()
    pred = np.ones(len(df))
    valid = np.ones(len(df), bool)
    valid[:6] = False                                       # moitié de la séquence 1 inutilisable
    pred[6:12] = np.nan                                     # l'autre moitié sans prédiction
    out = per_sequence_false_alarm(df, pred, valid)
    assert 1 not in out.index                               # plus assez de lignes (0 < MIN_NORMAL_ROWS)
    assert MIN_NORMAL_ROWS == 10
