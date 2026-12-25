"""make strava optional: activity source, trackless activities, email sign-in

Revision ID: a3f1c27d9e40
Revises: 4e443444fd8d
Create Date: 2026-12-23 16:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = 'a3f1c27d9e40'
down_revision: Union[str, None] = '4e443444fd8d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Every existing activity came from Strava (or its mocks), which is the default.
    op.add_column(
        'activities',
        sa.Column('source', sa.Text(), nullable=False, server_default='strava'),
    )
    op.alter_column('activities', 'raw_polyline', nullable=True)
    op.create_check_constraint(
        'ck_activities_source', 'activities', "source IN ('manual', 'gpx', 'strava')"
    )
    op.create_check_constraint(
        'ck_activities_track',
        'activities',
        "source = 'manual' OR raw_polyline IS NOT NULL",
    )

    op.create_table(
        'auth_identities',
        sa.Column('id', sqlmodel.sql.sqltypes.GUID(), nullable=False),
        sa.Column('user_id', sqlmodel.sql.sqltypes.GUID(), nullable=False),
        sa.Column('provider', sa.Text(), nullable=False),
        sa.Column('subject', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('provider', 'subject', name='uq_auth_identities_subject'),
    )
    op.create_index(
        op.f('ix_auth_identities_user_id'), 'auth_identities', ['user_id']
    )
    op.create_table(
        'email_logins',
        sa.Column('id', sqlmodel.sql.sqltypes.GUID(), nullable=False),
        sa.Column('email', sa.Text(), nullable=False),
        sa.Column('token_hash', sa.Text(), nullable=False),
        sa.Column('code_hash', sa.Text(), nullable=False),
        sa.Column('code_attempts', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.Column('used_at', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash'),
    )
    op.create_index(op.f('ix_email_logins_email'), 'email_logins', ['email'])


def downgrade() -> None:
    # Stops with an error if hikes were logged by hand: they have no track, and
    # deleting them is not this migration's decision to make.
    op.alter_column('activities', 'raw_polyline', nullable=False)
    op.drop_constraint('ck_activities_track', 'activities', type_='check')
    op.drop_constraint('ck_activities_source', 'activities', type_='check')
    op.drop_column('activities', 'source')
    op.drop_table('email_logins')
    op.drop_table('auth_identities')
