from math import cos, radians

import numpy as np
import pandas as pd

from model_service.stations import STATION_COORDINATES

WIND_FEATURES = ["wind_u", "wind_v"]
SPATIAL_FEATURES = ["nearby_pm25_mean", "upwind_pm25_mean"]
COMPASS = dict(zip(
    "N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW".split(),
    np.arange(16) * np.pi / 8, strict=True,
))


def add_spatial_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Derive wind and use only same-hour PM2.5 from other stations."""
    columns = ["station", "source_datetime", "pm25", "wind_speed"]
    result = frame[columns].copy()
    direction = frame.get("wind_direction", pd.Series(index=frame.index, dtype="string"))
    angle = direction.astype("string").str.strip().str.upper().map(COMPASS)
    speed = pd.to_numeric(result["wind_speed"], errors="coerce").fillna(0).clip(lower=0)
    result["wind_u"] = (-speed * np.sin(angle)).fillna(0)
    result["wind_v"] = (-speed * np.cos(angle)).fillna(0)

    lookup = result.pivot_table(
        index="source_datetime", columns="station", values="pm25", aggfunc="last"
    )
    for station, group in result.groupby("station"):
        readings = lookup.drop(columns=station, errors="ignore").reindex(group["source_datetime"])
        mean = readings.mean(axis=1).fillna(pd.Series(group["pm25"].to_numpy(), index=readings.index))
        result.loc[group.index, SPATIAL_FEATURES[0]] = mean.to_numpy()
        known = [other for other in readings.columns if other in STATION_COORDINATES]
        if station not in STATION_COORDINATES or not known:
            result.loc[group.index, SPATIAL_FEATURES[1]] = mean.to_numpy()
            continue
        lat, lon = STATION_COORDINATES[station]
        north = np.asarray([STATION_COORDINATES[s][0] - lat for s in known])
        east = np.asarray([(STATION_COORDINATES[s][1] - lon) * cos(radians(lat)) for s in known])
        distance = np.maximum(np.hypot(east, north), 0.005)
        theta = angle.loc[group.index].to_numpy(dtype=float, na_value=np.nan)[:, None]
        alignment = (east * np.sin(theta) + north * np.cos(theta)) / distance
        values = readings[known].to_numpy()
        weights = np.where(np.isfinite(values), np.maximum(alignment, 0) / distance, 0)
        denominator = weights.sum(axis=1)
        weighted = np.divide(
            (np.nan_to_num(values) * weights).sum(axis=1), denominator,
            out=mean.to_numpy(copy=True), where=np.isfinite(denominator) & (denominator > 0),
        )
        result.loc[group.index, SPATIAL_FEATURES[1]] = weighted
    return result[WIND_FEATURES + SPATIAL_FEATURES]
