from __future__ import annotations

import argparse
from pathlib import Path
from zipfile import ZipFile

import pandas as pd

from model_service.features import MEASUREMENT_COLUMNS, build_training_frame

RENAME_COLUMNS = {
    "PM2.5": "pm25",
    "PM10": "pm10",
    "SO2": "so2",
    "NO2": "no2",
    "CO": "co",
    "O3": "o3",
    "TEMP": "temperature",
    "PRES": "pressure",
    "DEWP": "dew_point",
    "RAIN": "rain",
    "WSPM": "wind_speed",
    "wd": "wind_direction",
}


def _normalise_station_frame(frame: pd.DataFrame, filename: str) -> pd.DataFrame:
    frame = frame.rename(columns=RENAME_COLUMNS)
    if "station" not in frame:
        frame["station"] = Path(filename).stem.removeprefix("PRSA_Data_").split("_2013")[0]
    frame["source_datetime"] = pd.to_datetime(frame[["year", "month", "day", "hour"]])
    return frame


def load_uci_csvs(raw_dir: Path) -> pd.DataFrame:
    frames = []
    for path in sorted(raw_dir.rglob("PRSA_Data_*.csv")):
        frames.append(_normalise_station_frame(pd.read_csv(path), path.name))

    # The official UCI download currently contains the station archive nested
    # inside the outer dataset archive. Reading members in-place avoids unsafe
    # recursive extraction and keeps the pipeline reproducible.
    if not frames:
        for archive in sorted(raw_dir.rglob("*.zip")):
            with ZipFile(archive) as bundle:
                members = sorted(
                    name
                    for name in bundle.namelist()
                    if Path(name).name.startswith("PRSA_Data_") and name.lower().endswith(".csv")
                )
                for member in members:
                    with bundle.open(member) as stream:
                        frames.append(_normalise_station_frame(pd.read_csv(stream), member))

    if not frames:
        raise FileNotFoundError(f"No PRSA station CSVs found under {raw_dir}")
    columns = ["station", "source_datetime", *MEASUREMENT_COLUMNS, "wind_direction"]
    observations = pd.concat(frames, ignore_index=True)[columns]
    return observations.sort_values(["source_datetime", "station"]).reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw/beijing-multisite"))
    parser.add_argument("--horizon", type=int, default=1)
    args = parser.parse_args()

    output_dir = Path("data/processed")
    output_dir.mkdir(parents=True, exist_ok=True)
    observations = load_uci_csvs(args.raw_dir)
    observations.to_parquet(output_dir / "observations.parquet", index=False)
    training = build_training_frame(observations, horizon=args.horizon)
    training = training.sort_values(["source_datetime", "station"]).reset_index(drop=True)
    training.to_parquet(output_dir / "training_features.parquet", index=False)
    print(f"observations={len(observations):,} training_rows={len(training):,}")


if __name__ == "__main__":
    main()
