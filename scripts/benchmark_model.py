from __future__ import annotations

import argparse
import gc
import json
import os
import time
from pathlib import Path

import joblib
import pandas as pd
import psutil


def rss_mb() -> float:
    return psutil.Process(os.getpid()).memory_info().rss / 1024 / 1024


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifacts", type=Path, default=Path("artifacts"))
    args = parser.parse_args()
    model_path = args.artifacts / "model.joblib"
    features_path = args.artifacts / "feature_columns.json"
    data_path = Path("data/processed/training_features.parquet")
    if not all(path.exists() for path in (model_path, features_path, data_path)):
        raise FileNotFoundError("Train the model before running the benchmark")
    columns = json.loads(features_path.read_text(encoding="utf-8"))
    from model_service.features import build_training_frame
    from model_service.spatial import SPATIAL_FEATURES, WIND_FEATURES

    wind = bool(set(columns).intersection(WIND_FEATURES))
    spatial = bool(set(columns).intersection(SPATIAL_FEATURES))
    if wind or spatial:
        observations = pd.read_parquet(
            "data/processed/observations.parquet", filters=[("source_datetime", ">=", pd.Timestamp("2017-02-25"))]
        )
        sample = build_training_frame(observations, wind=wind, spatial=spatial)[columns].tail(12).copy()
        del observations
    else:
        sample = pd.read_parquet(data_path, columns=columns).tail(12).copy()
    gc.collect()
    before = rss_mb()
    model = joblib.load(model_path)
    after_load = rss_mb()
    started = time.perf_counter()
    model.predict(sample)
    latency_ms = (time.perf_counter() - started) * 1000
    report = {
        "artifact_mb": round(model_path.stat().st_size / 1024 / 1024, 2),
        "rss_before_load_mb": round(before, 2),
        "rss_after_load_mb": round(after_load, 2),
        "model_rss_delta_mb": round(after_load - before, 2),
        "batch_12_latency_ms": round(latency_ms, 2),
        "fits_render_free_512mb": after_load < 400,
    }
    (args.artifacts / "benchmark.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
