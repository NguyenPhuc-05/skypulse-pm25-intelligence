import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from model_service.conformal import TARGET_COVERAGE, cutoff, prediction_band, radius_for
from model_service.features import build_training_frame, feature_columns
from model_service.spatial import SPATIAL_FEATURES, WIND_FEATURES
from training.train_models import TRAIN_END, VALID_END, candidate_models, evaluate, station_metrics


def intervals(frame: pd.DataFrame, estimates: np.ndarray, calibration: dict) -> dict:
    radius = np.asarray([
        radius_for(calibration, station, estimate)
        for station, estimate in zip(frame.station, estimates, strict=True)
    ])
    lower = np.maximum(0, estimates - radius)
    upper = estimates + radius
    actual = frame.pm25_target.to_numpy()
    return {
        "coverage": float(((actual >= lower) & (actual <= upper)).mean()),
        "width": float((upper - lower).mean()),
        "rows": len(actual),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Fit and calibrate a fixed Random Forest configuration")
    parser.add_argument("--variant", choices=("baseline", "wind", "spatial", "combined"))
    args = parser.parse_args()
    artifacts = Path("artifacts")
    columns = json.loads((artifacts / "feature_columns.json").read_text(encoding="utf-8"))
    metrics = json.loads((artifacts / "metrics.json").read_text(encoding="utf-8"))
    if args.variant:
        columns = feature_columns(
            wind=args.variant in {"wind", "combined"}, spatial=args.variant in {"spatial", "combined"}
        )
    source = pd.read_parquet("data/processed/observations.parquet")
    data = build_training_frame(
        source, wind=bool(set(columns) & set(WIND_FEATURES)), spatial=bool(set(columns) & set(SPATIAL_FEATURES)),
    ).sort_values(["source_datetime", "station"])
    train = data.loc[data.source_datetime < TRAIN_END]
    validation = data.loc[(data.source_datetime > TRAIN_END) & (data.source_datetime < VALID_END)].copy()
    # Calibrate on a contiguous late-validation block with the estimator fit on training only.
    boundary = pd.Timestamp("2016-05-01")
    calibration_rows = validation.loc[validation.source_datetime >= boundary].copy()
    test = data.loc[data.source_datetime > VALID_END]
    model = candidate_models(columns, fast=False)[metrics["model_name"]]
    model.fit(train[columns], train.pm25_target)
    cal_predictions = np.maximum(0, model.predict(calibration_rows[columns]))
    calibration_rows["residual"] = np.abs(calibration_rows.pm25_target.to_numpy() - cal_predictions)
    calibration_rows["level"] = [prediction_band(value) for value in cal_predictions]
    new_version = f'{metrics["model_name"]}-{args.variant or "current"}-conformal-v1'
    calibration = {
        "model_version": new_version,
        "target_coverage": TARGET_COVERAGE,
        "radius": cutoff(calibration_rows.residual.to_numpy()),
        "stations": {
            station: {
                "radius": cutoff(group.residual.to_numpy()),
                "levels": {
                    str(level): cutoff(bucket.residual.to_numpy())
                    for level, bucket in group.groupby("level") if len(bucket) >= 40
                },
            }
            for station, group in calibration_rows.groupby("station")
        },
    }
    score, estimates = evaluate(model, test[columns], test.pm25_target)
    summary = intervals(test, estimates, calibration)
    old = metrics["test"]
    metrics.update(
        model_version=new_version, test=score,
        per_station_test=station_metrics(test, estimates),
        interval_coverage=summary["coverage"], interval_width=summary["width"],
        interval_per_station={
            station: intervals(group, group["estimate"].to_numpy(), calibration)
            for station, group in test.assign(estimate=estimates).groupby("station")
        },
        conformal_experiment={"before_test": old, "calibration_from": str(boundary), "calibration_rows": len(calibration_rows)},
    )
    out = Path("data/processed/conformal")
    out.mkdir(exist_ok=True)
    joblib.dump(model, out / "model.joblib", compress=3)
    metrics["artifact_bytes"] = (out / "model.joblib").stat().st_size
    for name, payload in {"conformal": calibration, "metrics": metrics}.items():
        (out / f"{name}.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (out / "feature_columns.json").write_text(json.dumps(columns, indent=2), encoding="utf-8")
    print(score, summary)


if __name__ == "__main__":
    main()
