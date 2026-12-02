from __future__ import annotations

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
    model_path = Path("artifacts/model.joblib")
    features_path = Path("artifacts/feature_columns.json")
    data_path = Path("data/processed/training_features.parquet")
    if not all(path.exists() for path in (model_path, features_path, data_path)):
        raise FileNotFoundError("Train the model before running the benchmark")
    before = rss_mb()
    model = joblib.load(model_path)
    after_load = rss_mb()
    columns = json.loads(features_path.read_text(encoding="utf-8"))
    sample = pd.read_parquet(data_path, columns=columns).tail(12)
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
    Path("artifacts/benchmark.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
