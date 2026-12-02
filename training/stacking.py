from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.linear_model import Ridge
from sklearn.model_selection import TimeSeriesSplit


@dataclass
class FittedTimeStack:
    estimators_: list[tuple[str, object]]
    final_estimator_: object

    def predict(self, frame: pd.DataFrame) -> np.ndarray:
        base = np.column_stack([estimator.predict(frame) for _, estimator in self.estimators_])
        return np.asarray(self.final_estimator_.predict(base), dtype=float)


def fit_time_aware_stack(
    estimators: list[tuple[str, object]],
    X: pd.DataFrame,
    y: pd.Series,
    timestamps: pd.Series,
    n_splits: int = 5,
) -> FittedTimeStack:
    """Fit stacking with rolling-origin OOF predictions grouped by timestamp."""
    unique_times = np.array(sorted(pd.to_datetime(timestamps).unique()))
    splitter = TimeSeriesSplit(n_splits=n_splits)
    oof = np.full((len(X), len(estimators)), np.nan, dtype=float)
    timestamp_values = pd.to_datetime(timestamps).to_numpy()
    for train_time_idx, valid_time_idx in splitter.split(unique_times):
        train_mask = np.isin(timestamp_values, unique_times[train_time_idx])
        valid_mask = np.isin(timestamp_values, unique_times[valid_time_idx])
        for column, (_, estimator) in enumerate(estimators):
            fold_model = clone(estimator)
            fold_model.fit(X.loc[train_mask], y.loc[train_mask])
            oof[valid_mask, column] = fold_model.predict(X.loc[valid_mask])

    usable = np.isfinite(oof).all(axis=1)
    if usable.sum() < 100:
        raise ValueError("Not enough out-of-fold rows for time-aware stacking")
    meta = Ridge(alpha=1.0)
    meta.fit(oof[usable], y.loc[usable])
    fitted = []
    for name, estimator in estimators:
        final_model = clone(estimator)
        final_model.fit(X, y)
        fitted.append((name, final_model))
    return FittedTimeStack(fitted, meta)
