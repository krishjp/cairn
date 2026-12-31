"""
Vector tiles with every trail, for the map people explore. Far out a trail is smaller
than a dot, so there tiles have points: one for each spot where trails start.
Between the two, tiles have both.
"""

import gzip

from sqlmodel import Session, text

from app.services.kept import Kept

LINES_FROM = 7
POINTS_TO = 7
# Imports add trails rarely, and one that shows an hour late is fine
KEPT_S = 3600
MAX_KEPT = 2000

# `is_inactive` and sections, which lie on their trail, are left out of both. Points come
# from the search index: reading a line for its start takes seconds for half a country.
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
        SELECT ST_SnapToGrid(ST_Transform(s.start_at, 3857), :smallest) AS spot
        FROM trail_search s
        WHERE s.parent_id IS NULL AND s.start_at && ST_Transform(
            -- Dots beside the square reach into it
            ST_TileEnvelope(:z, :x, :y, margin => 0.0625), 4326
        )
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

kept_tiles: Kept[bytes] = Kept(KEPT_S, MAX_KEPT)


def tile(z: int, x: int, y: int, session: Session) -> bytes:
    """Gzipped. Kept for a while, since everyone starts from the same view."""
    key = (z, x, y)
    made = kept_tiles.get(key)
    if made is not None:
        return made
    pixel = WORLD_M / 2**z / TILE_PX
    layers = []
    if z >= LINES_FROM:
        # The furthest out has the most trails, and there a pixel is plenty
        layers.append((LINES, pixel if z == LINES_FROM else pixel / 2))
    if z <= POINTS_TO:
        layers.append((POINTS, pixel * 2))
    square = {"z": z, "x": x, "y": y}
    # Layers are one tile when they follow each other
    data = b"".join(
        bytes(session.execute(query, {**square, "smallest": smallest}).scalar() or b"")
        for query, smallest in layers
    )
    packed = gzip.compress(data, 6)
    kept_tiles.keep(key, packed)
    return packed
