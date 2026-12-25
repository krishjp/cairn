"""Descriptions from Wikipedia, which has articles with the same names elsewhere."""

from unittest.mock import MagicMock

import pytest

from app import enrich_routes
from app.services.trail_line import TrailLine

TRAIL = TrailLine([(6.0, 50.0), (6.0, 50.03)])
BY_THE_TRAIL = {"lat": 50.01, "lon": 6.02}  # 1.4 km away


@pytest.mark.parametrize(
    "article,expected",
    [
        ({"type": "standard", "coordinates": BY_THE_TRAIL}, "About it"),
        ({"type": "standard", "coordinates": {"lat": 51, "lon": 6.0}}, None),
        ({"type": "standard"}, None),
        ({"type": "disambiguation", "coordinates": BY_THE_TRAIL}, None),
    ],
)
def test_only_articles_about_a_place_by_the_trail_are_used(
    monkeypatch, article, expected
):
    answer = MagicMock(status_code=200)
    answer.json.return_value = {"extract": "About it", **article}
    get = MagicMock(return_value=answer)
    monkeypatch.setattr(enrich_routes.requests, "get", get)
    assert enrich_routes.fetch_wikipedia_summary("Rim Trail", TRAIL) == expected
    assert get.call_args.kwargs["timeout"]
