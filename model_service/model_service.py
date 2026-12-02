from __future__ import annotations

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from model_service.conformal import radius_for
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
        self.calibration: dict | None = None
        self.error_analysis: dict | None = None
        self.feature_columns = feature_columns()

        if feature_path.exists():
            self.feature_columns = json.loads(feature_path.read_text(encoding="utf-8"))
        if metrics_path.exists():
            self.metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
            self.model_version = self.metrics.get("model_version", model_version)
        calibration_path = metrics_path.with_name("conformal.json")
        if calibration_path.exists():
            calibration = json.loads(calibration_path.read_text(encoding="utf-8"))
            if calibration.get("model_version") == self.model_version:
                self.calibration = calibration
        analysis_path = metrics_path.with_name("error_analysis.json")
        if analysis_path.exists():
            analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
            if analysis.get("model_version") == self.model_version:
                self.error_analysis = analysis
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
        default_radius = float(self.metrics.get("test", {}).get("rmse", 12.0))
        radii = [
            radius_for(self.calibration, str(row.get("station")), value) if self.calibration else default_radius
            for row, value in zip(rows, values, strict=True)
        ]
        return [
            {
                "prediction": float(value),
                "lower_bound": float(max(0.0, value - radius)),
                "upper_bound": float(value + radius),
            }
            for value, radius in zip(values, radii, strict=True)
        ]

    def metadata(self) -> dict:
        return {
            "model_loaded": self.loaded,
            "fallback_active": self.fallback_active,
            "model_name": self.model_name,
            "model_version": self.model_version,
            "feature_count": len(self.feature_columns),
            "error_band": {
                "method": "split_conformal",
                "target_coverage": self.calibration["target_coverage"],
                "test_coverage": self.metrics.get("interval_coverage"),
                "test_mean_width": self.metrics.get("interval_width"),
            } if self.calibration else {
                "method": "symmetric_test_rmse",
                "radius": float(self.metrics.get("test", {}).get("rmse", 12.0)),
            },
            "metrics": self.metrics,
            "error_analysis": self.error_analysis,
        }
