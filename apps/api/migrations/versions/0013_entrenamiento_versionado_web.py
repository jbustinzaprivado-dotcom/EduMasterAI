"""Entrenamiento versionado desde la web (§9.1, §11.5, §15.1).

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-30 19:50:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0013'
down_revision: Union[str, Sequence[str], None] = '0012'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def upgrade() -> None:
    with op.batch_alter_table('model_versions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('spec', JSON_TYPE, nullable=True))
    with op.batch_alter_table('imported_datasets', schema=None) as batch_op:
        batch_op.add_column(sa.Column('rows_json', JSON_TYPE, nullable=True))
    op.create_table(
        'training_runs',
        sa.Column('organization_id', sa.Uuid(), nullable=False),
        sa.Column('dataset_version', sa.String(length=64), nullable=False),
        sa.Column('source', sa.String(length=16), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('metrics', JSON_TYPE, nullable=False),
        sa.Column('model_version_id', sa.Uuid(), nullable=True),
        sa.Column('created_by', sa.Uuid(), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ['organization_id'], ['organizations.id'],
            name=op.f('fk_training_runs_organization_id_organizations'), ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['model_version_id'], ['model_versions.id'],
            name=op.f('fk_training_runs_model_version_id_model_versions'), ondelete='SET NULL',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_training_runs')),
    )
    with op.batch_alter_table('training_runs', schema=None) as batch_op:
        batch_op.create_index('ix_training_runs_org_created', ['organization_id', 'created_at'], unique=False)
        batch_op.create_index(op.f('ix_training_runs_organization_id'), ['organization_id'], unique=False)


def downgrade() -> None:
    op.drop_table('training_runs')
    with op.batch_alter_table('imported_datasets', schema=None) as batch_op:
        batch_op.drop_column('rows_json')
    with op.batch_alter_table('model_versions', schema=None) as batch_op:
        batch_op.drop_column('spec')
