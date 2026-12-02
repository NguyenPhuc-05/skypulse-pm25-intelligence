from math import ceil

import numpy as np

TARGET_COVERAGE = 0.80
EDGES = (35, 75, 150)


def prediction_band(value: float) -> int:
    return int(np.searchsorted(EDGES, value, side="right"))


def cutoff(errors: np.ndarray) -> float:
    ordered = np.sort(errors)
    rank = min(len(ordered), ceil((len(ordered) + 1) * TARGET_COVERAGE))
    return float(ordered[rank - 1])


def radius_for(calibration: dict, station: str, estimate: float) -> float:
    station_data = calibration["stations"].get(station, {})
    return station_data.get("levels", {}).get(
        str(prediction_band(estimate)), station_data.get("radius", calibration["radius"])
    )
