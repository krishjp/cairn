"""Descriptions from Wikipedia, which has articles with the same names elsewhere."""

from unittest.mock import MagicMock

import pytest

from app import enrich_routes
from app.api.deps import get_current_user
from app.core.config import settings
from app.main import app
from app.models.models import CanonicalRoute, User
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


def test_credits_list_each_article_once(client, session):
    user = User(display_name="Reader", username="credit_reader")
    session.add(user)
    article = "https://en.wikipedia.org/wiki/Rim_Trail"
    for name, source in (("Rim B", article), ("Rim A", article), ("Plain", None)):
        session.add(
            CanonicalRoute(
                name=name,
                geometry="LINESTRING(0 0, 1 1)",
                description="Words.",
                description_source=source,
            )
        )
    session.commit()
    app.dependency_overrides[get_current_user] = lambda: user

    res = client.get(f"{settings.API_V1_STR}/routes/credits")

    assert res.json() == [{"url": article, "trails": ["Rim A", "Rim B"]}]
