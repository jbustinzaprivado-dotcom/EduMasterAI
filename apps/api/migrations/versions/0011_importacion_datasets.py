"""Importación de fichas de dataset como candidatas (§11.5, reglas 82-87).

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-27 23:10:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0011'
down_revision: Union[str, Sequence[str], None] = '0010'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'imported_datasets',
        sa.Column('organization_id', sa.Uuid(), nullable=False),
        sa.Column('name', sa.String(length=64), nullable=False),
        sa.Column('version', sa.String(length=64), nullable=False),
        sa.Column('course_code', sa.String(length=32), nullable=True),
        sa.Column('rows', sa.Integer(), nullable=False),
        sa.Column('sha256', sa.String(length=64), nullable=False),
        sa.Column('sheet', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('checksum_verified', sa.Boolean(), nullable=False),
        sa.Column('imported_by', sa.Uuid(), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('imported_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.CheckConstraint("status IN ('candidate', 'approved', 'rejected')", name=op.f('ck_imported_datasets_status')),
        sa.ForeignKeyConstraint(
            ['organization_id'], ['organizations.id'],
            name=op.f('fk_imported_datasets_organization_id_organizations'), ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_imported_datasets')),
        sa.UniqueConstraint(
            'organization_id', 'course_code', 'name', 'version', name='uq_imported_datasets_org_course_name_version',
        ),
    )
    with op.batch_alter_table('imported_datasets', schema=None) as batch_op:
        batch_op.create_index('ix_imported_datasets_org_status', ['organization_id', 'status'], unique=False)
        batch_op.create_index(op.f('ix_imported_datasets_organization_id'), ['organization_id'], unique=False)


def downgrade() -> None:
    op.drop_table('imported_datasets')
