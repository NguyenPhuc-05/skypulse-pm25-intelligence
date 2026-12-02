from datetime import timedelta

import numpy as np
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler

from model_service.features import LAGS


def project_windows(buffers: dict[str, tuple[dict, ...]]) -> dict:
    offsets = [0, *LAGS]
    span = max(offsets)
    points = []
    rows = []
    for station, observations in sorted(buffers.items()):
        for end in range(span, len(observations)):
            window = observations[end - span : end + 1]
            latest = window[-1]["source_datetime"]
            if any(row["source_datetime"] != latest - timedelta(hours=span - i) for i, row in enumerate(window)):
                continue
            values = np.asarray([window[span - offset].get("pm25") for offset in offsets], dtype=float)
            if not np.isfinite(values).all():
                continue
            rows.append(values)
            points.append({"station": station, "source_datetime": latest, "pm25": float(values[0])})

    result = {
        "offset_hours": offsets,
        "explained_variance": [],
        "points": [],
    }
    if len(rows) < 4:
        return result
    matrix = StandardScaler().fit_transform(rows)
    if not np.any(matrix):
        return result
    pca = PCA(n_components=3, svd_solver="full")
    coordinates = pca.fit_transform(matrix)
    result["explained_variance"] = pca.explained_variance_ratio_.tolist()
    result["points"] = [
        {**point, "components": scores.tolist()}
        for point, scores in zip(points, coordinates, strict=True)
    ]
    return result
