from __future__ import annotations

import json
from pathlib import Path

import joblib
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score


def main() -> None:
    data = pd.read_parquet("data/processed/training_features.parquet")
    metrics_path = Path("artifacts/metrics.json")
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    columns = json.loads(Path("artifacts/feature_columns.json").read_text(encoding="utf-8"))
    model = joblib.load("artifacts/model.joblib")
    test = data[pd.to_datetime(data.source_datetime) > pd.Timestamp(metrics["split"]["valid_end"])]
    prediction = model.predict(test[columns])
    report = {
        "mae": mean_absolute_error(test.pm25_target, prediction),
        "rmse": mean_squared_error(test.pm25_target, prediction) ** 0.5,
        "r2": r2_score(test.pm25_target, prediction),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
