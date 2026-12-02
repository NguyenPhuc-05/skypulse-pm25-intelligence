from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import (
    ExtraTreesRegressor,
    HistGradientBoostingRegressor,
    RandomForestRegressor,
    VotingRegressor,
)
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from model_service.features import feature_columns
from training.stacking import fit_time_aware_stack

TRAIN_END = pd.Timestamp("2015-12-31 23:00:00")
VALID_END = pd.Timestamp("2016-08-31 23:00:00")
RANDOM_STATE = 42


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def preprocessor(columns: list[str]) -> ColumnTransformer:
    numeric = [column for column in columns if column != "station"]
    return ColumnTransformer(
        [
            ("station", OneHotEncoder(handle_unknown="ignore", sparse_output=False), ["station"]),
            ("numeric", "passthrough", numeric),
        ],
        sparse_threshold=0,
    )


def pipeline(model, columns: list[str]) -> Pipeline:
    return Pipeline([("preprocessor", preprocessor(columns)), ("model", model)])


def evaluate(model, X: pd.DataFrame, y: pd.Series) -> tuple[dict, np.ndarray]:
    started = time.perf_counter()
    predictions = np.clip(np.asarray(model.predict(X), dtype=float), 0, None)
    return (
        {
            "mae": float(mean_absolute_error(y, predictions)),
            "rmse": float(mean_squared_error(y, predictions) ** 0.5),
            "r2": float(r2_score(y, predictions)),
            "inference_seconds": round(time.perf_counter() - started, 4),
        },
        predictions,
    )


def station_metrics(frame: pd.DataFrame, predictions: np.ndarray) -> dict:
    scored = frame[["station", "pm25_target"]].copy()
    scored["prediction"] = predictions
    output = {}
    for station, group in scored.groupby("station"):
        output[station] = {
            "mae": float(mean_absolute_error(group["pm25_target"], group["prediction"])),
            "rmse": float(mean_squared_error(group["pm25_target"], group["prediction"]) ** 0.5),
            "rows": int(len(group)),
        }
    return output


def candidate_models(columns: list[str], fast: bool) -> dict[str, object]:
    # Keep the final ensemble small enough for GitHub's artifact limit and a
    # 512 MB Render instance while retaining diverse, nonlinear learners.
    trees = 24 if fast else 72
    iterations = 50 if fast else 220
    rf = RandomForestRegressor(
        n_estimators=trees,
        max_depth=18 if fast else 20,
        max_leaf_nodes=None if fast else 4095,
        min_samples_leaf=2 if fast else 3,
        max_features=0.7,
        n_jobs=-1,
        random_state=RANDOM_STATE,
    )
    extra = ExtraTreesRegressor(
        n_estimators=trees,
        max_depth=18 if fast else 20,
        max_leaf_nodes=None if fast else 4095,
        min_samples_leaf=2 if fast else 3,
        max_features=0.85,
        n_jobs=-1,
        random_state=RANDOM_STATE,
    )
    hgb = HistGradientBoostingRegressor(
        max_iter=iterations,
        learning_rate=0.06,
        max_leaf_nodes=31,
        l2_regularization=0.1,
        random_state=RANDOM_STATE,
    )
    return {
        "random_forest": pipeline(rf, columns),
        "extra_trees": pipeline(extra, columns),
        "hist_gradient_boosting": pipeline(hgb, columns),
        "voting_ensemble": pipeline(
            VotingRegressor(
                [("rf", rf), ("extra", extra), ("hgb", hgb)],
                weights=[0.4, 0.35, 0.25],
                n_jobs=-1,
            ),
            columns,
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=Path("data/processed/training_features.parquet"))
    parser.add_argument("--fast", action="store_true")
    parser.add_argument("--include-stacking", action="store_true")
    args = parser.parse_args()

    data = pd.read_parquet(args.input).sort_values(["source_datetime", "station"]).reset_index(drop=True)
    columns = feature_columns()
    train = data[data.source_datetime <= TRAIN_END].copy()
    valid = data[(data.source_datetime > TRAIN_END) & (data.source_datetime <= VALID_END)].copy()
    test = data[data.source_datetime > VALID_END].copy()
    if min(len(train), len(valid), len(test)) == 0:
        raise ValueError("Configured time split produced an empty partition")
    if args.fast:
        train = train.tail(min(len(train), 40_000)).reset_index(drop=True)
        valid = valid.head(min(len(valid), 10_000)).reset_index(drop=True)
        test = test.head(min(len(test), 10_000)).reset_index(drop=True)

    X_train, y_train = train[columns], train["pm25_target"]
    X_valid, y_valid = valid[columns], valid["pm25_target"]
    models = candidate_models(columns, args.fast)
    validation = {
        "persistence_baseline": {
            "mae": float(mean_absolute_error(y_valid, valid["pm25_lag_1"])),
            "rmse": float(mean_squared_error(y_valid, valid["pm25_lag_1"]) ** 0.5),
            "r2": float(r2_score(y_valid, valid["pm25_lag_1"])),
        }
    }
    for name, model in models.items():
        started = time.perf_counter()
        model.fit(X_train, y_train)
        validation[name], _ = evaluate(model, X_valid, y_valid)
        validation[name]["fit_seconds"] = round(time.perf_counter() - started, 3)

    if args.include_stacking:
        stack_estimators = [
            (name, models[name]) for name in ("random_forest", "extra_trees", "hist_gradient_boosting")
        ]
        stack = fit_time_aware_stack(stack_estimators, X_train, y_train, train["source_datetime"])
        validation["time_aware_stacking"], _ = evaluate(stack, X_valid, y_valid)
        models["time_aware_stacking"] = stack

    best_name = min(models, key=lambda name: validation[name]["rmse"])
    train_valid = pd.concat([train, valid], ignore_index=True).sort_values(["source_datetime", "station"])
    if best_name == "time_aware_stacking":
        base = candidate_models(columns, args.fast)
        best_model = fit_time_aware_stack(
            [(name, base[name]) for name in ("random_forest", "extra_trees", "hist_gradient_boosting")],
            train_valid[columns],
            train_valid["pm25_target"],
            train_valid["source_datetime"],
        )
    else:
        best_model = candidate_models(columns, args.fast)[best_name]
        best_model.fit(train_valid[columns], train_valid["pm25_target"])

    test_result, test_predictions = evaluate(best_model, test[columns], test["pm25_target"])
    artifact_dir = Path("artifacts")
    artifact_dir.mkdir(exist_ok=True)
    model_path = artifact_dir / "model.joblib"
    joblib.dump(best_model, model_path, compress=3)
    (artifact_dir / "feature_columns.json").write_text(json.dumps(columns, indent=2), encoding="utf-8")
    metrics = {
        "model_name": best_name,
        "model_version": f"{best_name}-v1",
        "dataset_sha256": sha256(args.input),
        "split": {
            "train_end": str(TRAIN_END),
            "valid_end": str(VALID_END),
            "train_rows": len(train),
            "valid_rows": len(valid),
            "test_rows": len(test),
        },
        "validation": validation,
        "test": test_result,
        "per_station_test": station_metrics(test, test_predictions),
        "artifact_bytes": model_path.stat().st_size,
        "feature_count": len(columns),
        "fast_mode": args.fast,
    }
    (artifact_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
