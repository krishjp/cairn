"""recognise a recording that is uploaded again

Revision ID: b2c7e5d90a34
Revises: a6d4f0b82e15
Create Date: 2026-12-25 18:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b2c7e5d90a34"
down_revision: Union[str, None] = "a6d4f0b82e15"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("activities", sa.Column("recording_id", sa.Uuid(), nullable=True))
    op.create_unique_constraint(
        "uq_activities_user_recording", "activities", ["user_id", "recording_id"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_activities_user_recording", "activities", type_="unique")
    op.drop_column("activities", "recording_id")
