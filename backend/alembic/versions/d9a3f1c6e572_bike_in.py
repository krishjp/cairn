"""how far it is to ride to a trail cars can't get to

Revision ID: d9a3f1c6e572
Revises: f4d7a2c8e519
Create Date: 2027-01-02 12:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d9a3f1c6e572"
down_revision: Union[str, None] = "f4d7a2c8e519"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("canonical_routes", sa.Column("bike_in_m", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("canonical_routes", "bike_in_m")
