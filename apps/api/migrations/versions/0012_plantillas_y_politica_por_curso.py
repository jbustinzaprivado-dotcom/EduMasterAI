"""Plantillas de dataset por nivel y política visible de variables por curso (§9.8, §11.5).

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-27 23:40:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0012'
down_revision: Union[str, Sequence[str], None] = '0011'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def upgrade() -> None:
    op.create_table(
        'dataset_templates',
        sa.Column('organization_id', sa.Uuid(), nullable=True),
        sa.Column('code', sa.String(length=32), nullable=False),
        sa.Column('name', sa.String(length=80), nullable=False),
        sa.Column('level', sa.String(length=16), nullable=False),
        sa.Column('version', sa.String(length=32), nullable=False),
        sa.Column('sheet', JSON_TYPE, nullable=False),
        sa.Column('checksum', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('created_by', sa.Uuid(), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.CheckConstraint("level IN ('basico', 'intermedio', 'avanzado')", name=op.f('ck_dataset_templates_level')),
        sa.CheckConstraint("status IN ('active', 'retired')", name=op.f('ck_dataset_templates_status')),
        sa.ForeignKeyConstraint(
            ['organization_id'], ['organizations.id'],
            name=op.f('fk_dataset_templates_organization_id_organizations'), ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_dataset_templates')),
        sa.UniqueConstraint('organization_id', 'code', 'version', name='uq_dataset_templates_org_code_version'),
    )
    with op.batch_alter_table('dataset_templates', schema=None) as batch_op:
        batch_op.create_index('ix_dataset_templates_org_level', ['organization_id', 'level'], unique=False)
        batch_op.create_index(op.f('ix_dataset_templates_organization_id'), ['organization_id'], unique=False)

    op.create_table(
        'course_risk_policies',
        sa.Column('offering_id', sa.Uuid(), nullable=False),
        sa.Column('organization_id', sa.Uuid(), nullable=False),
        sa.Column('template_id', sa.Uuid(), nullable=True),
        sa.Column('level', sa.String(length=16), nullable=False),
        sa.Column('selected_groups', JSON_TYPE, nullable=False),
        sa.Column('weights', JSON_TYPE, nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('updated_by', sa.Uuid(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ['offering_id'], ['course_offerings.id'],
            name=op.f('fk_course_risk_policies_offering_id_course_offerings'), ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['organization_id'], ['organizations.id'],
            name=op.f('fk_course_risk_policies_organization_id_organizations'), ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['template_id'], ['dataset_templates.id'],
            name=op.f('fk_course_risk_policies_template_id_dataset_templates'), ondelete='RESTRICT',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_course_risk_policies')),
        sa.UniqueConstraint('offering_id', name='uq_course_risk_policies_offering'),
    )
    with op.batch_alter_table('course_risk_policies', schema=None) as batch_op:
        batch_op.create_index('ix_course_risk_policies_organization_id', ['organization_id'], unique=False)
        batch_op.create_index(op.f('ix_course_risk_policies_offering_id'), ['offering_id'], unique=False)


def downgrade() -> None:
    op.drop_table('course_risk_policies')
    op.drop_table('dataset_templates')
