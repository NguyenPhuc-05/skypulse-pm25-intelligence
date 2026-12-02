from __future__ import annotations

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from model_service.features import feature_columns


class ModelService:
    def __init__(
        self,
        model_path: Path,
        feature_path: Path,
        metrics_path: Path,
        model_version: str,
        allow_fallback: bool = False,
    ) -> None:
        self.model_version = model_version
        self.metrics: dict = {}
        self.loaded = False
        self.fallback_active = False
        self.model = None
        self.feature_columns = feature_columns()

        if feature_path.exists():
            self.feature_columns = json.loads(feature_path.read_text(encoding="utf-8"))
        if metrics_path.exists():
            self.metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
            self.model_version = self.metrics.get("model_version", model_version)
        if model_path.exists():
            self.model = joblib.load(model_path)
            self.loaded = True
        elif allow_fallback:
            self.fallback_active = True
        else:
            raise FileNotFoundError(f"Model artifact not found: {model_path}")

    @property
    def model_name(self) -> str:
        if self.fallback_active:
            return "persistence-fallback"
        return str(self.metrics.get("model_name", type(self.model).__name__))

    def predict(self, rows: list[dict[str, object]]) -> list[dict[str, float]]:
        frame = pd.DataFrame(rows).reindex(columns=self.feature_columns)
        if self.fallback_active:
            values = pd.to_numeric(frame.get("pm25_lag_1"), errors="coerce").to_numpy()
        else:
            values = np.asarray(self.model.predict(frame), dtype=float)
        values = np.clip(values, 0, None)
        # This is an explicit error reference band, not a calibrated prediction interval.
        radius = float(self.metrics.get("test", {}).get("rmse", 12.0))
        return [
            {
                "prediction": float(value),
                "lower_bound": float(max(0.0, value - radius)),
                "upper_bound": float(value + radius),
            }
            for value in values
        ]

    def metadata(self) -> dict:
        return {
            "model_loaded": self.loaded,
            "fallback_active": self.fallback_active,
            "model_name": self.model_name,
            "model_version": self.model_version,
            "feature_count": len(self.feature_columns),
            "error_band": {
                "method": "symmetric_test_rmse",
                "radius": float(self.metrics.get("test", {}).get("rmse", 12.0)),
            },
            "metrics": self.metrics,
        }
