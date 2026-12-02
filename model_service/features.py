from __future__ import annotations

from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from model_service.spatial import SPATIAL_FEATURES, WIND_FEATURES, add_spatial_features

MEASUREMENT_COLUMNS = [
    "pm25",
    "pm10",
    "so2",
    "no2",
    "co",
    "o3",
    "temperature",
    "pressure",
    "dew_point",
    "rain",
    "wind_speed",
]
LAGS = [1, 2, 3, 6, 12, 24]
ROLLING_WINDOWS = [3, 6, 12, 24]
FORWARD_FILL_LIMIT = 6
TIME_FEATURE_COLUMNS = [
    "hour_sin",
    "hour_cos",
    "dow_sin",
    "dow_cos",
    "month_sin",
    "month_cos",
]


def feature_columns(*, wind: bool = False, spatial: bool = False) -> list[str]:
    lag_columns = [f"pm25_lag_{lag}" for lag in LAGS]
    rolling_columns = [
        name for window in ROLLING_WINDOWS for name in (f"pm25_roll_mean_{window}", f"pm25_roll_std_{window}")
    ]
    return [
        "station", *MEASUREMENT_COLUMNS, *TIME_FEATURE_COLUMNS, *lag_columns, *rolling_columns,
        *(WIND_FEATURES if wind else ()), *(SPATIAL_FEATURES if spatial else ()),
    ]


def _model_timestamp(value: object, timezone_name: str) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is not None:
        return timestamp.tz_convert(ZoneInfo(timezone_name)).tz_localize(None)
    return timestamp


def add_time_features(
    frame: pd.DataFrame,
    datetime_column: str = "source_datetime",
) -> pd.DataFrame:
    result = frame.copy()
    dt = pd.to_datetime(result[datetime_column])
    result["hour_sin"] = np.sin(2 * np.pi * dt.dt.hour / 24)
    result["hour_cos"] = np.cos(2 * np.pi * dt.dt.hour / 24)
    result["dow_sin"] = np.sin(2 * np.pi * dt.dt.dayofweek / 7)
    result["dow_cos"] = np.cos(2 * np.pi * dt.dt.dayofweek / 7)
    result["month_sin"] = np.sin(2 * np.pi * (dt.dt.month - 1) / 12)
    result["month_cos"] = np.cos(2 * np.pi * (dt.dt.month - 1) / 12)
    return result


def build_training_frame(
    observations: pd.DataFrame,
    horizon: int = 1,
    max_forward_fill: int = FORWARD_FILL_LIMIT,
    *,
    wind: bool = False,
    spatial: bool = False,
) -> pd.DataFrame:
    required = {"station", "source_datetime", *MEASUREMENT_COLUMNS}
    missing = required - set(observations.columns)
    if missing:
        raise ValueError(f"Missing required columns: {sorted(missing)}")

    frame = observations.copy()
    frame["source_datetime"] = pd.to_datetime(frame["source_datetime"])
    frame = frame.sort_values(["station", "source_datetime"]).reset_index(drop=True)
    frame[MEASUREMENT_COLUMNS] = frame.groupby("station")[MEASUREMENT_COLUMNS].ffill(limit=max_forward_fill)
    if wind or spatial:
        frame = frame.join(add_spatial_features(frame))
    frame = add_time_features(frame)

    grouped = frame.groupby("station", group_keys=False)
    for lag in LAGS:
        frame[f"pm25_lag_{lag}"] = grouped["pm25"].shift(lag)

    past_pm25 = grouped["pm25"].shift(1)
    for window in ROLLING_WINDOWS:
        station_past = past_pm25.groupby(frame["station"])
        frame[f"pm25_roll_mean_{window}"] = (
            station_past.rolling(window).mean().reset_index(level=0, drop=True)
        )
        frame[f"pm25_roll_std_{window}"] = station_past.rolling(window).std().reset_index(level=0, drop=True)

    frame["pm25_target"] = grouped["pm25"].shift(-horizon)
    return frame.dropna(subset=[*feature_columns(wind=wind, spatial=spatial), "pm25_target"]).reset_index(drop=True)


def build_latest_feature(
    station_frame: pd.DataFrame,
    timezone_name: str = "Asia/Shanghai",
    *,
    wind: bool = False,
    spatial: bool = False,
    peers: pd.DataFrame | None = None,
) -> dict[str, object] | None:
    if len(station_frame) < max(LAGS) + 1:
        return None
    frame = station_frame.copy().sort_values("source_datetime").reset_index(drop=True)
    if frame["pm25"].tail(max(LAGS) + 1).isna().any():
        return None
    if wind or spatial:
        frame[MEASUREMENT_COLUMNS] = frame[MEASUREMENT_COLUMNS].ffill(limit=FORWARD_FILL_LIMIT)

    latest = frame.iloc[-1].to_dict()
    timestamp = _model_timestamp(latest["source_datetime"], timezone_name)
    latest.update(
        {
            "hour_sin": float(np.sin(2 * np.pi * timestamp.hour / 24)),
            "hour_cos": float(np.cos(2 * np.pi * timestamp.hour / 24)),
            "dow_sin": float(np.sin(2 * np.pi * timestamp.dayofweek / 7)),
            "dow_cos": float(np.cos(2 * np.pi * timestamp.dayofweek / 7)),
            "month_sin": float(np.sin(2 * np.pi * (timestamp.month - 1) / 12)),
            "month_cos": float(np.cos(2 * np.pi * (timestamp.month - 1) / 12)),
        }
    )
    for lag in LAGS:
        latest[f"pm25_lag_{lag}"] = float(frame["pm25"].iloc[-1 - lag])
    for window in ROLLING_WINDOWS:
        past = frame["pm25"].iloc[-window - 1 : -1]
        latest[f"pm25_roll_mean_{window}"] = float(past.mean())
        latest[f"pm25_roll_std_{window}"] = float(past.std())

    if wind or spatial:
        current = frame.tail(1)
        if peers is not None:
            peer_rows = peers.sort_values(["station", "source_datetime"]).copy()
            peer_rows["pm25"] = peer_rows.groupby("station")["pm25"].ffill(limit=FORWARD_FILL_LIMIT)
            peer_rows = peer_rows.loc[peer_rows.source_datetime == frame.iloc[-1]["source_datetime"]]
            current = pd.concat([current, peer_rows], ignore_index=True)
        latest.update(add_spatial_features(current).iloc[0].to_dict())

    return {column: latest.get(column) for column in feature_columns(wind=wind, spatial=spatial)}
