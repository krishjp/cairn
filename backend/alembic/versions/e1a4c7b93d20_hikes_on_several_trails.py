"""hikes on several trails

Revision ID: e1a4c7b93d20
Revises: d9f3b6a21c57
Create Date: 2026-12-24 18:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e1a4c7b93d20"
down_revision: Union[str, None] = "d9f3b6a21c57"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("activities", sa.Column("part_of_id", sa.Uuid(), nullable=True))
    op.create_index("ix_activities_part_of_id", "activities", ["part_of_id"])
    op.create_foreign_key(
        "fk_activities_part_of",
        "activities",
        "activities",
        ["part_of_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("fk_activities_part_of", "activities", type_="foreignkey")
    op.drop_index("ix_activities_part_of_id", table_name="activities")
    op.drop_column("activities", "part_of_id")
