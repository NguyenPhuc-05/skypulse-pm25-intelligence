import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from model_service.features import build_training_frame
from model_service.spatial import SPATIAL_FEATURES, WIND_FEATURES
from training.train_models import VALID_END


def summarize(frame: pd.DataFrame) -> dict:
    error = frame["predicted"] - frame["pm25_target"]
    baseline = frame["pm25_lag_1"] - frame["pm25_target"]
    return {
        "count": len(frame),
        "mae": float(error.abs().mean()),
        "rmse": float(np.sqrt(np.square(error).mean())),
        "bias": float(error.mean()),
        "persistence_mae": float(baseline.abs().mean()),
        "persistence_rmse": float(np.sqrt(np.square(baseline).mean())),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifacts", type=Path, default=Path("artifacts"))
    artifacts = parser.parse_args().artifacts
    columns = json.loads((artifacts / "feature_columns.json").read_text(encoding="utf-8"))
    metrics = json.loads((artifacts / "metrics.json").read_text(encoding="utf-8"))
    observations = pd.read_parquet("data/processed/observations.parquet")
    data = build_training_frame(
        observations,
        wind=bool(set(columns) & set(WIND_FEATURES)),
        spatial=bool(set(columns) & set(SPATIAL_FEATURES)),
    )
    test = data.loc[data.source_datetime > VALID_END].copy()
    model = joblib.load(artifacts / "model.joblib")
    test["predicted"] = np.maximum(0, model.predict(test[columns]))
    test["pollution"] = pd.cut(
        test["pm25_target"], [-np.inf, 35, 75, 150, np.inf],
        labels=["<35", "35–<75", "75–<150", "≥150"], right=False,
    )
    test["hour"] = (test["source_datetime"] + pd.Timedelta(hours=1)).dt.hour
    test["wind"] = test["wind_direction"].astype("string").fillna("unknown")
    output = {"model_version": metrics["model_version"], "summary": summarize(test)}
    for column in ("pollution", "hour", "wind"):
        output[column] = {
            str(label): summarize(rows)
            for label, rows in test.groupby(column, observed=True)
        }
    (artifacts / "error_analysis.json").write_text(
        json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(output["pollution"].get("≥150"))


if __name__ == "__main__":
    main()
