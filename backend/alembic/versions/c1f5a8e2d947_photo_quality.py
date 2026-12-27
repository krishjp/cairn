"""how good each review photo is, and the cover each trail has

Revision ID: c1f5a8e2d947
Revises: b8d4f0a26c53
Create Date: 2026-12-26

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from app.services.photo_quality import quality

revision: str = "c1f5a8e2d947"
down_revision: Union[str, Sequence[str], None] = "b8d4f0a26c53"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("review_photos", sa.Column("quality", sa.Float(), nullable=True))
    # Filled as trail pages are first loaded
    op.create_table(
        "trail_covers",
        sa.Column(
            "canonical_route_id",
            sa.Integer(),
            sa.ForeignKey("canonical_routes.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "photo_id",
            sa.Uuid(),
            sa.ForeignKey("review_photos.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    # Score the ones already there, one at a time as each is a whole picture
    photos = sa.table(
        "review_photos",
        sa.column("id", sa.Uuid()),
        sa.column("data", sa.LargeBinary()),
        sa.column("quality", sa.Float()),
    )
    connection = op.get_bind()
    for id in connection.execute(sa.select(photos.c.id)).scalars().all():
        data = connection.execute(
            sa.select(photos.c.data).where(photos.c.id == id)
        ).scalar_one()
        connection.execute(
            photos.update()
            .where(photos.c.id == id)
            .values(quality=quality(bytes(data)))
        )


def downgrade() -> None:
    op.drop_table("trail_covers")
    op.drop_column("review_photos", "quality")
