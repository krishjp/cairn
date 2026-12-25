"""track who asked for a sign-in email, for rate limits

Revision ID: c4e8a1d37b90
Revises: b7d2e84c1f56
Create Date: 2026-12-23 17:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c4e8a1d37b90'
down_revision: Union[str, None] = 'b7d2e84c1f56'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('email_logins', sa.Column('ip_hash', sa.Text(), nullable=True))
    op.create_index(op.f('ix_email_logins_ip_hash'), 'email_logins', ['ip_hash'])


def downgrade() -> None:
    op.drop_index(op.f('ix_email_logins_ip_hash'), table_name='email_logins')
    op.drop_column('email_logins', 'ip_hash')
