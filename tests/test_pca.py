from datetime import UTC, datetime, timedelta

import pytest

from forecast_app.pca import project_windows


def test_pca_projects_contiguous_windows_on_shared_axes():
    start = datetime(2013, 3, 1, tzinfo=UTC)
    observations = tuple(
        {"source_datetime": start + timedelta(hours=i), "pm25": (i * i) % 101}
        for i in range(29)
    )
    gap = observations[:12] + observations[13:]
    result = project_windows({"Complete": observations, "Gap": gap})
    assert len(result["points"]) == 5
    assert all(item["station"] == "Complete" for item in result["points"])
    assert result["points"][0]["source_datetime"] == start + timedelta(hours=24)
    assert all(len(item["components"]) == 3 for item in result["points"])
    assert 0 < sum(result["explained_variance"]) <= 1 + 1e-12
    assert result["offset_hours"] == [0, 1, 2, 3, 6, 12, 24]


@pytest.mark.parametrize("count", [10, 29])
def test_pca_returns_empty_for_warmup_or_constant_data(count):
    start = datetime(2013, 3, 1, tzinfo=UTC)
    rows = tuple(
        {"source_datetime": start + timedelta(hours=i), "pm25": 18}
        for i in range(count)
    )
    assert project_windows({"Station": rows})["points"] == []
