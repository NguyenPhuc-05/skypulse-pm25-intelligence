from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from model_service.conformal import cutoff
from model_service.model_service import ModelService


def test_conformal_quantile_achieves_nominal_coverage_on_ordered_fixture():
    errors = np.arange(1.0, 101.0)
    assert np.mean(errors <= cutoff(errors)) == 0.81


class ConstantModel:
    def predict(self, _frame):
        return np.array([50.0])


def test_error_band_is_explicitly_based_on_test_rmse(tmp_path: Path, monkeypatch):
    metrics_path = tmp_path / "metrics.json"
    metrics_path.write_text(
        json.dumps({"model_name": "test-model", "test": {"rmse": 10.0}}),
        encoding="utf-8",
    )
    model_path = tmp_path / "model.joblib"
    model_path.touch()
    monkeypatch.setattr("model_service.model_service.joblib.load", lambda _path: ConstantModel())

    service = ModelService(
        model_path,
        tmp_path / "missing-features.json",
        metrics_path,
        "test-v1",
    )
    prediction = service.predict([{"pm25_lag_1": 50.0}])[0]

    assert prediction == {"prediction": 50.0, "lower_bound": 40.0, "upper_bound": 60.0}
    assert service.metadata()["error_band"] == {
        "method": "symmetric_test_rmse",
        "radius": 10.0,
    }


def test_serving_loads_matching_conformal_threshold(tmp_path: Path, monkeypatch):
    model_path = tmp_path / "model.joblib"
    model_path.touch()
    monkeypatch.setattr("model_service.model_service.joblib.load", lambda _path: ConstantModel())
    (tmp_path / "conformal.json").write_text(json.dumps({
        "model_version": "test-v1",
        "target_coverage": 0.8,
        "radius": 12,
        "stations": {"Dongsi": {"radius": 10, "levels": {"1": 7}}},
    }), encoding="utf-8")
    service = ModelService(model_path, tmp_path / "features.json", tmp_path / "metrics.json", "test-v1")
    assert service.metadata()["error_band"]["method"] == "split_conformal"
    assert service.predict([{"station": "Dongsi"}])[0] == {
        "prediction": 50.0, "lower_bound": 43.0, "upper_bound": 57.0,
    }
