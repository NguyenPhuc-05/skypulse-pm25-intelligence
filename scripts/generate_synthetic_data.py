from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from model_service.features import build_training_frame

STATIONS = [
    "Aotizhongxin",
    "Changping",
    "Dingling",
    "Dongsi",
    "Guanyuan",
    "Gucheng",
    "Huairou",
    "Nongzhanguan",
    "Shunyi",
    "Tiantan",
    "Wanliu",
    "Wanshouxigong",
]


def main() -> None:
    rng = np.random.default_rng(42)
    timestamps = pd.date_range("2013-01-01", "2017-02-28 23:00", freq="h")
    rows = []
    for station_index, station in enumerate(STATIONS):
        hour = np.arange(len(timestamps))
        seasonal = 22 * np.sin(2 * np.pi * hour / (24 * 365)) + 8 * np.sin(2 * np.pi * hour / 24)
        pm25 = np.maximum(2, 55 + station_index * 1.8 + seasonal + rng.normal(0, 9, len(hour)))
        for i, timestamp in enumerate(timestamps):
            rows.append(
                {
                    "station": station,
                    "source_datetime": timestamp,
                    "pm25": pm25[i],
                    "pm10": pm25[i] * 1.35 + rng.normal(0, 4),
                    "so2": max(0, 12 + rng.normal(0, 3)),
                    "no2": max(0, 35 + rng.normal(0, 7)),
                    "co": max(0, 900 + rng.normal(0, 120)),
                    "o3": max(0, 45 + rng.normal(0, 8)),
                    "temperature": 14 + 12 * np.sin(2 * np.pi * i / (24 * 365)) + rng.normal(0, 2),
                    "pressure": 1015 + rng.normal(0, 7),
                    "dew_point": 4 + rng.normal(0, 5),
                    "rain": max(0, rng.normal(0, 0.5)),
                    "wind_speed": max(0.1, rng.normal(2.1, 0.7)),
                    "wind_direction": "NE",
                }
            )
    observations = pd.DataFrame(rows)
    output = Path("data/processed")
    output.mkdir(parents=True, exist_ok=True)
    observations.to_parquet(output / "observations.parquet", index=False)
    build_training_frame(observations).to_parquet(output / "training_features.parquet", index=False)
    print(f"Generated {len(observations):,} synthetic observations")


if __name__ == "__main__":
    main()
