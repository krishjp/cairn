"""
Vector tiles with every trail, for the map people explore. Far out a trail is smaller
than a dot, so there tiles have points: one for each spot where trails start.
"""

import gzip
import time
from collections import OrderedDict
from threading import Lock

from sqlmodel import Session, text

# From here in, trails are lines
LINES_FROM = 8
# Imports add trails rarely, and one that shows an hour late is fine
KEPT_S = 3600
MAX_KEPT = 2000

# `is_inactive` and sections, which lie on their trail, are left out of both
LINES = text(
    """
    WITH square AS (SELECT ST_TileEnvelope(:z, :x, :y) AS box),
    found AS (
        SELECT r.id, r.name,
            ST_AsMVTGeom(
                ST_Simplify(ST_Transform(r.geometry, 3857), :smallest),
                square.box, 4096, 64, true
            ) AS geom
        FROM canonical_routes r, square
        WHERE r.geometry && ST_Transform(square.box, 4326)
            AND r.parent_id IS NULL AND r.is_inactive IS NOT TRUE
    )
    SELECT ST_AsMVT(found, 'trails', 4096, 'geom', 'id') FROM found
    WHERE geom IS NOT NULL
    """
)
POINTS = text(
    """
    WITH square AS (SELECT ST_TileEnvelope(:z, :x, :y) AS box),
    starts AS (
        SELECT ST_SnapToGrid(
            ST_Transform(ST_StartPoint(r.geometry), 3857), :smallest
        ) AS spot
        FROM canonical_routes r, square
        WHERE r.geometry && ST_Transform(square.box, 4326)
            AND r.parent_id IS NULL AND r.is_inactive IS NOT TRUE
    ),
    found AS (
        SELECT count(*)::int AS trails, ST_AsMVTGeom(spot, square.box) AS geom
        FROM starts, square GROUP BY spot, square.box
    )
    SELECT ST_AsMVT(found, 'starts', 4096, 'geom') FROM found WHERE geom IS NOT NULL
    """
)
WORLD_M = 40_075_016.68
# On a screen a tile is 512 pixels wide
TILE_PX = 512

_kept: OrderedDict[tuple[int, int, int], tuple[float, bytes]] = OrderedDict()
_lock = Lock()


def forget_tiles() -> None:
    with _lock:
        _kept.clear()


def tile(z: int, x: int, y: int, session: Session) -> bytes:
    """Gzipped. Kept for a while, since everyone starts from the same view."""
    key = (z, x, y)
    with _lock:
        made = _kept.get(key)
        if made and time.monotonic() - made[0] < KEPT_S:
            _kept.move_to_end(key)
            return made[1]
    pixel = WORLD_M / 2**z / TILE_PX
    is_lines = z >= LINES_FROM
    data = session.execute(
        LINES if is_lines else POINTS,
        {"z": z, "x": x, "y": y, "smallest": pixel / 2 if is_lines else pixel * 2},
    ).scalar()
    packed = gzip.compress(bytes(data or b""), 6)
    with _lock:
        _kept[key] = (time.monotonic(), packed)
        while len(_kept) > MAX_KEPT:
            _kept.popitem(last=False)
    return packed
