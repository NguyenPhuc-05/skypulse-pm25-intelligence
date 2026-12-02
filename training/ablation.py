import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

from model_service.features import build_training_frame, feature_columns
from training.train_models import TRAIN_END, VALID_END, candidate_models


def scores(frame: pd.DataFrame, predictions: np.ndarray) -> dict:
    scored = frame.assign(prediction=predictions)

    def metrics(rows: pd.DataFrame) -> dict:
        actual, predicted = rows["pm25_target"], rows["prediction"]
        return {
            "mae": float(mean_absolute_error(actual, predicted)),
            "rmse": float(mean_squared_error(actual, predicted) ** 0.5),
            "r2": float(r2_score(actual, predicted)),
            "rows": len(rows),
        }

    return {
        **metrics(scored),
        "per_station": {station: metrics(rows) for station, rows in scored.groupby("station")},
    }


def main() -> None:
    source = pd.read_parquet("data/processed/observations.parquet")
    data = build_training_frame(source, wind=True, spatial=True)
    data = data.sort_values(["source_datetime", "station"]).reset_index(drop=True)
    train = data.loc[data.source_datetime <= TRAIN_END]
    validation = data.loc[(data.source_datetime > TRAIN_END) & (data.source_datetime <= VALID_END)]
    test = data.loc[data.source_datetime > VALID_END]
    development = data.loc[data.source_datetime <= VALID_END]
    reports = {
        "persistence": {
            "validation": scores(validation, validation["pm25_lag_1"].to_numpy()),
            "test": scores(test, test["pm25_lag_1"].to_numpy()),
        },
    }
    variants = {"baseline": (False, False), "wind": (True, False), "spatial": (False, True), "combined": (True, True)}
    for name, (wind, spatial) in variants.items():
        columns = feature_columns(wind=wind, spatial=spatial)
        model = candidate_models(columns, fast=False)["random_forest"]
        model.fit(train[columns], train["pm25_target"])
        reports[name] = {"validation": scores(validation, model.predict(validation[columns]))}
        print(name, reports[name]["validation"]["rmse"], flush=True)
    winner = min(variants, key=lambda name: reports[name]["validation"]["rmse"])
    for name, (wind, spatial) in variants.items():
        columns = feature_columns(wind=wind, spatial=spatial)
        model = candidate_models(columns, fast=False)["random_forest"]
        model.fit(development[columns], development["pm25_target"])
        reports[name]["test"] = scores(test, model.predict(test[columns]))
        print(name, reports[name]["test"]["rmse"], flush=True)
        if name == winner:
            joblib.dump(model, "data/processed/ablation_model.joblib", compress=3)
    output = {"winner": winner, "columns": feature_columns(wind=variants[winner][0], spatial=variants[winner][1]), "variants": reports}
    Path("data/processed/ablation.json").write_text(json.dumps(output, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
