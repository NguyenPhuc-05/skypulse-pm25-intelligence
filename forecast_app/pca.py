from datetime import timedelta

import numpy as np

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
    matrix = np.asarray(rows)
    scale = matrix.std(axis=0)
    if not np.any(scale):
        return result
    matrix = (matrix - matrix.mean(axis=0)) / np.where(scale > 0, scale, 1)
    _, singular_values, axes = np.linalg.svd(matrix, full_matrices=False)
    strongest = np.argmax(np.abs(axes), axis=1)
    signs = np.sign(axes[np.arange(len(axes)), strongest])
    coordinates = matrix @ (axes[:3] * signs[:3, None]).T
    energy = singular_values**2
    result["explained_variance"] = (energy[:3] / energy.sum()).tolist()
    result["points"] = [
        {**point, "components": scores.tolist()}
        for point, scores in zip(points, coordinates, strict=True)
    ]
    return result
