"""Tests du chargeur de dataset par nom de colonne (ia/datasets/loader.py)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from ia.datasets.loader import DatasetError, load_dataset  # noqa: E402


def make_frame(final_names=True):
    """Petit dataset synthétique : 3 séquences (train, val, test), 5 lignes chacune."""
    rows = []
    for sid, split, bld in [(1, "train", "b1"), (2, "val", "b2"), (3, "test", "b1")]:
        for i in range(5):
            rows.append({"seq_id": sid, "bldg": bld, "ts_ms": 1_790_000_000_000 + (sid * 100 + i) * 600_000,
                         "t_c": 15.0 + i, "crack_mm": 0.3, "rms_g": 0.004, "peak_g": 0.015, "crest": 3.7,
                         "f_hz": 6.8, "f_healthy_hz": 6.85, "regime": "normal",
                         "shock_label": 0, "state_label": 0, "split": split,
                         "fault_type": "none", "fault_sensor": "none"})
    df = pd.DataFrame(rows)
    df.loc[1, ["fault_type", "fault_sensor"]] = ["crack_oor", "crack"]
    df.loc[2, "shock_label"] = 1
    if not final_names:
        df = df.rename(columns={"bldg": "building", "t_c": "temp_c"})
        df["ts_ms"] = pd.to_datetime(df["ts_ms"], unit="ms").dt.strftime("%Y-%m-%dT%H:%M:%S")
        df = df.rename(columns={"ts_ms": "timestamp"})
    return df


def write(tmp_path, df, name="d.csv"):
    p = tmp_path / name
    df.to_csv(p, index=False)
    return p


@pytest.mark.parametrize("final_names", [True, False])
def test_both_naming_conventions_give_same_canonical_frame(tmp_path, final_names):
    d = load_dataset(write(tmp_path, make_frame(final_names)))
    for c in ("bldg", "ts_ms", "t_c"):
        assert c in d.columns
    assert set(d["bldg"]) == {"building1", "building2"}
    assert set(d["regime"]) == {"healthy"}
    assert d["ts_ms"].dtype == np.int64


def test_timestamp_iso_is_converted_to_milliseconds(tmp_path):
    a = load_dataset(write(tmp_path, make_frame(True), "a.csv"))
    b = load_dataset(write(tmp_path, make_frame(False), "b.csv"))
    assert (a["ts_ms"].to_numpy() == b["ts_ms"].to_numpy()).all()


def test_fault_type_none_is_a_string_not_missing(tmp_path):
    d = load_dataset(write(tmp_path, make_frame()))
    assert d["fault_type"].isna().sum() == 0
    assert (d["fault_type"] == "none").sum() == len(d) - 1
    assert d["has_fault"].sum() == 1


def test_oracle_flag_is_fault_or_shock(tmp_path):
    d = load_dataset(write(tmp_path, make_frame()))
    assert d["oracle_flag"].sum() == 2        # une panne + un choc


def test_order_of_columns_does_not_matter(tmp_path):
    df = make_frame()
    d = load_dataset(write(tmp_path, df[list(df.columns[::-1])]))
    assert len(d) == len(df) and "t_c" in d.columns


def test_missing_required_column_is_reported_by_name(tmp_path):
    with pytest.raises(DatasetError, match="crack_mm"):
        load_dataset(write(tmp_path, make_frame().drop(columns=["crack_mm"])))


def test_missing_file_and_unknown_regime_and_bad_label(tmp_path):
    with pytest.raises(DatasetError):
        load_dataset(tmp_path / "absent.csv")
    df = make_frame(); df.loc[0, "regime"] = "inconnu"
    with pytest.raises(DatasetError, match="regime"):
        load_dataset(write(tmp_path, df))
    df = make_frame(); df.loc[0, "state_label"] = 3
    with pytest.raises(DatasetError, match="state_label"):
        load_dataset(write(tmp_path, df, "x.csv"))


def test_sequence_in_two_splits_is_rejected(tmp_path):
    df = make_frame(); df.loc[0, "split"] = "test"
    with pytest.raises(DatasetError, match="plusieurs splits"):
        load_dataset(write(tmp_path, df))


def test_nan_and_duplicate_timestamps_are_rejected(tmp_path):
    df = make_frame(); df.loc[3, "f_hz"] = np.nan
    with pytest.raises(DatasetError):
        load_dataset(write(tmp_path, df))
    df = make_frame(); df.loc[1, "ts_ms"] = df.loc[0, "ts_ms"]
    with pytest.raises(DatasetError, match="double"):
        load_dataset(write(tmp_path, df, "y.csv"))


def test_legacy_sensor_fault_column_and_v0_regime(tmp_path):
    df = make_frame().drop(columns=["fault_type", "fault_sensor"])
    df["sensor_fault"] = 0
    df.loc[1, "sensor_fault"] = 1
    d = load_dataset(write(tmp_path, df))
    assert d["has_fault"].sum() == 1 and "sensor_fault" not in d.columns
    df = make_frame().drop(columns=["fault_type", "fault_sensor"])
    df.loc[1, "regime"] = "sensor_fault"                      # forme du dataset v0
    assert load_dataset(write(tmp_path, df, "v0.csv"))["has_fault"].sum() == 1


@pytest.mark.skipif(not (ROOT / "04_Donnees" / "dataset_v0.csv").exists(), reason="dataset_v0 absent")
def test_real_v0_loads_with_expected_shape():
    d = load_dataset(ROOT / "04_Donnees" / "dataset_v0.csv")
    assert d.shape[0] == 960 and set(d["bldg"]) == {"building1", "building2"}
    assert int(d["has_fault"].sum()) == 67


@pytest.mark.skipif(not (ROOT / "04_Donnees" / "dataset_v1.csv").exists(), reason="dataset_v1 absent")
def test_real_v1_loads_and_has_no_leakage():
    d = load_dataset(ROOT / "04_Donnees" / "dataset_v1.csv")
    assert len(d) >= 1000 and set(d["split"]) == {"train", "val", "test"}
    assert (d.groupby("seq_id")["split"].nunique() == 1).all()