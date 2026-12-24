"""Limits on what people can send, and what the server gives away."""

import pytest
from sqlmodel import Session, text

from app.services.gpx import GpxError, parse_gpx
from app.services.trail_line import TrailLine


def gpx(points) -> bytes:
    body = "".join(f'<trkpt lat="{lat}" lon="{lon}"/>' for lon, lat in points)
    return f'<gpx version="1.1"><trk><trkseg>{body}</trkseg></trk></gpx>'.encode()


@pytest.mark.parametrize(
    "points, problem",
    [
        ([(0, 0), (0, 0.6)], "jumps more than 50 km"),
        ([(0, 0.4 * (i % 2)) for i in range(30)], "longer than 1,000 km"),
        ([(0, i % 2 / 10_000) for i in range(100_001)], "more than 100,000 points"),
    ],
)
def test_gpx_limits(points, problem):
    with pytest.raises(GpxError, match=problem):
        parse_gpx(gpx(points))


def test_trail_line_stays_small_for_huge_jumps():
    line = TrailLine([(0, 0), (170, 0)] * 100)

    assert len(line.points) < 102_000
    assert len(line.points) == len(line.at)


def test_indexes_by_user(session: Session):
    names = session.exec(
        text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
    ).all()

    assert {"ix_activities_user_id", "ix_comparisons_user_id"} <= {n for (n,) in names}
