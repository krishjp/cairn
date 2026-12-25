"""how long a hike took, rests included

Revision ID: a9e2c4f7b183
Revises: c4d7a1e90b52
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a9e2c4f7b183"
down_revision: Union[str, None] = "c4d7a1e90b52"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "activities", sa.Column("elapsed_time", sa.BigInteger(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("activities", "elapsed_time")
