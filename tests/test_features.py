from __future__ import annotations

import numpy as np
import pandas as pd

from model_service.features import (
    MEASUREMENT_COLUMNS,
    build_latest_feature,
    build_training_frame,
    feature_columns,
)


def observations(hours: int = 32) -> pd.DataFrame:
    frame = pd.DataFrame(
        {
            "station": ["Dongsi"] * hours,
            "source_datetime": pd.date_range("2026-01-01", periods=hours, freq="h"),
            "pm25": np.arange(hours, dtype=float),
        }
    )
    for index, column in enumerate(MEASUREMENT_COLUMNS[1:], start=1):
        frame[column] = np.arange(hours, dtype=float) + index
    return frame


def test_lag_and_rolling_use_only_the_past():
    training = build_training_frame(observations())
    row = training.loc[training.source_datetime == pd.Timestamp("2026-01-02 00:00")].iloc[0]
    assert row.pm25_lag_1 == 23
    assert row.pm25_roll_mean_3 == np.mean([21, 22, 23])
    assert row.pm25_target == 25


def test_realtime_features_match_training_contract():
    source = observations(34)
    training = build_training_frame(source)
    target_time = pd.Timestamp("2026-01-02 07:00")
    expected = training.loc[training.source_datetime == target_time].iloc[0]
    latest = build_latest_feature(source[source.source_datetime <= target_time])
    assert latest is not None
    assert list(latest) == feature_columns()
    for column in feature_columns():
        if column == "station":
            assert latest[column] == expected[column]
        else:
            assert np.isclose(float(latest[column]), float(expected[column]), equal_nan=True)
