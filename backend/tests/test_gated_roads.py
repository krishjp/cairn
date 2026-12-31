"""Which roads can be driven, and which are only walked."""

import re

import pytest

from app.services import osm
from app.services.osm_files import _is_gated_road, _is_road


FILTER = re.compile(r'\["(\w+)"(=|!=|~|!~)"([^"]*)"\]')


def asked_for(selectors, tags) -> bool:
    """Whether the map server would send a way with these tags, as it reads them."""

    def has(key, how, value) -> bool:
        tag = tags.get(key, "")
        same = bool(re.search(value, tag)) if "~" in how else tag == value
        return not same if "!" in how else same

    return any(all(has(*f) for f in FILTER.findall(each)) for each in selectors)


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
        ({"highway": "service", "vehicle": "no"}, False, True),
        ({"highway": "service", "motorcar": "no"}, False, True),
        (
            {"highway": "service", "motor_vehicle": "private", "motorcar": "yes"},
            True,
            False,
        ),
        (
            {"highway": "service", "motor_vehicle": "no", "access": "private"},
            False,
            False,
        ),
        ({"highway": "service", "vehicle": "no", "foot": "no"}, False, False),
    ],
)
def test_roads(tags, drive, walk):
    assert (_is_road(tags), _is_gated_road(tags)) == (drive, walk)
    # From a file and from the server alike
    assert (asked_for(osm.ROADS, tags), asked_for(osm.GATED, tags)) == (drive, walk)
