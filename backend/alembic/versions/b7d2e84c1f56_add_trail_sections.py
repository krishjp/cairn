"""add trail sections, trail points and section suggestions

Revision ID: b7d2e84c1f56
Revises: a3f1c27d9e40
Create Date: 2026-12-23 17:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7d2e84c1f56'
down_revision: Union[str, None] = 'a3f1c27d9e40'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('canonical_routes', sa.Column('aliases', sa.Text(), nullable=True))
    op.add_column('canonical_routes', sa.Column('length_m', sa.Float(), nullable=True))
    op.add_column('canonical_routes', sa.Column('parent_id', sa.Integer(), nullable=True))
    op.add_column('canonical_routes', sa.Column('start_m', sa.Float(), nullable=True))
    op.add_column('canonical_routes', sa.Column('end_m', sa.Float(), nullable=True))
    # Trails imported before this keep their old shape, and so a wrong length, until
    # they are seeded again.
    op.execute(
        "UPDATE canonical_routes SET length_m = ST_Length(geometry::geography)"
    )
    op.create_foreign_key(
        'fk_canonical_routes_parent', 'canonical_routes', 'canonical_routes',
        ['parent_id'], ['id'],
    )
    op.create_index(
        op.f('ix_canonical_routes_parent_id'), 'canonical_routes', ['parent_id']
    )
    op.create_check_constraint(
        'ck_canonical_routes_section',
        'canonical_routes',
        "(parent_id IS NULL AND start_m IS NULL AND end_m IS NULL)"
        " OR (parent_id IS NOT NULL AND parent_id <> id"
        " AND start_m >= 0 AND end_m > start_m)",
    )

    op.create_table(
        'trail_points',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('route_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('kind', sa.Text(), nullable=False),
        sa.Column('distance_m', sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(['route_id'], ['canonical_routes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_trail_points_route_id'), 'trail_points', ['route_id'])
    op.create_table(
        'section_suggestions',
        sa.Column('activity_id', sa.Uuid(), nullable=False),
        sa.Column('route_id', sa.Integer(), nullable=True),
        sa.Column('start_m', sa.Float(), nullable=True),
        sa.Column('end_m', sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(['activity_id'], ['activities.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['route_id'], ['canonical_routes.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('activity_id'),
    )


def downgrade() -> None:
    # Sections stay as ordinary trails, since people may have ranked them.
    op.drop_table('section_suggestions')
    op.drop_table('trail_points')
    op.drop_constraint('ck_canonical_routes_section', 'canonical_routes', type_='check')
    op.drop_index(op.f('ix_canonical_routes_parent_id'), table_name='canonical_routes')
    op.drop_constraint('fk_canonical_routes_parent', 'canonical_routes', type_='foreignkey')
    for column in ('end_m', 'start_m', 'parent_id', 'length_m', 'aliases'):
        op.drop_column('canonical_routes', column)
