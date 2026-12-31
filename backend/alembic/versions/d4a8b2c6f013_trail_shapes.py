"""Store whether each trail is a loop, a path to a loop, or out and back.

Revision ID: d4a8b2c6f013
Revises: c3f7a1d5e902
"""

import sqlalchemy as sa
from alembic import op
from shapely import wkb

from app.services.trail_line import TrailLine

revision = "d4a8b2c6f013"
down_revision = "c3f7a1d5e902"
branch_labels = None
depends_on = None

BATCH = 2000


def upgrade() -> None:
    op.add_column("canonical_routes", sa.Column("shape", sa.Text(), nullable=True))
    connection = op.get_bind()
    select = sa.text(
        "SELECT id, ST_AsBinary(geometry) FROM canonical_routes"
        " WHERE id > :after ORDER BY id LIMIT :batch"
    )
    update = sa.text("UPDATE canonical_routes SET shape = :shape WHERE id = :id")
    after = 0
    while rows := connection.execute(select, {"after": after, "batch": BATCH}).all():
        shapes = [
            {"id": id, "shape": TrailLine.of(wkb.loads(bytes(line))).shape}
            for id, line in rows
        ]
        connection.execute(update, shapes)
        after = rows[-1][0]


def downgrade() -> None:
    op.drop_column("canonical_routes", "shape")
