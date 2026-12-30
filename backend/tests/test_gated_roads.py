"""Which roads can be driven, and which are only walked."""

import pytest

from app.services.osm_files import _is_gated_road, _is_road


@pytest.mark.parametrize(
    "tags,drive,walk",
    [
        ({"highway": "service"}, True, False),
        (
            {"highway": "service", "motor_vehicle": "private", "foot": "yes"},
            False,
            True,
        ),
        ({"highway": "service", "motor_vehicle": "no"}, False, True),
        ({"highway": "service", "access": "private"}, False, False),
        ({"highway": "service", "access": "no", "foot": "yes"}, False, True),
        ({"highway": "residential", "access": "no", "motorcar": "yes"}, True, False),
        ({"highway": "path"}, False, False),
    ],
)
def test_roads(tags, drive, walk):
    assert (_is_road(tags), _is_gated_road(tags)) == (drive, walk)
