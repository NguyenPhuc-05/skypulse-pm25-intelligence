import json
from pathlib import Path

import joblib
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

from model_service.features import feature_columns
from training.stacking import fit_time_aware_stack
from training.train_models import VALID_END, candidate_models, evaluate, sha256, station_metrics


def main() -> None:
    data_path = Path("data/processed/training_features.parquet")
    metrics_path = Path("artifacts/metrics.json")
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    if metrics["fast_mode"] or sha256(data_path) != metrics["dataset_sha256"]:
        raise ValueError("Comparison requires the same dataset as the production artifact")
    data = pd.read_parquet(data_path).sort_values(["source_datetime", "station"]).reset_index(drop=True)
    development = data.loc[data.source_datetime <= VALID_END]
    test = data.loc[data.source_datetime > VALID_END]
    columns = feature_columns()
    models = candidate_models(columns, fast=False)
    fit_x, fit_y = development[columns], development["pm25_target"]
    y = test["pm25_target"]
    baseline = test["pm25_lag_1"]
    comparison = {
        "persistence_baseline": {
            "mae": float(mean_absolute_error(y, baseline)),
            "rmse": float(mean_squared_error(y, baseline) ** 0.5),
            "r2": float(r2_score(y, baseline)),
            "per_station": station_metrics(test, baseline.to_numpy()),
        },
    }
    for name, model in models.items():
        print(f"Evaluating {name}", flush=True)
        if name == metrics["model_name"]:
            model = joblib.load("artifacts/model.joblib")
        else:
            model.fit(fit_x, fit_y)
        score, predictions = evaluate(model, test[columns], y)
        comparison[name] = {**score, "per_station": station_metrics(test, predictions)}
    print("Evaluating time-aware stacking", flush=True)
    stack = fit_time_aware_stack(
        [(name, models[name]) for name in ("random_forest", "extra_trees", "hist_gradient_boosting")],
        fit_x, fit_y, development["source_datetime"],
    )
    score, predictions = evaluate(stack, test[columns], y)
    comparison["time_aware_stacking"] = {**score, "per_station": station_metrics(test, predictions)}
    metrics["test_comparison"] = comparison
    metrics_path.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    for name, score in comparison.items():
        print(name, {key: round(score[key], 4) for key in ("mae", "rmse", "r2")})


if __name__ == "__main__":
    main()
