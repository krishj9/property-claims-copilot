"""gate 3 schema: partner delegations, access refs, and a2a inspection tables

Revision ID: 0003_gate3_mcp_a2a
Revises: 0002_gate2_rag_fraud
Create Date: 2026-11-28 15:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0003_gate3_mcp_a2a'
down_revision: Union[str, Sequence[str], None] = '0002_gate2_rag_fraud'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'partner_delegations',
        sa.Column('delegation_id', sa.String(length=64), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('claim_id', sa.String(length=64), nullable=False),
        sa.Column('claim_version', sa.Integer(), nullable=False),
        sa.Column('partner_id', sa.String(length=64), nullable=False),
        sa.Column('evidence_ids', sa.JSON(), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False, server_default='active'),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_by', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('delegation_id'),
    )
    op.create_index(op.f('ix_partner_delegations_tenant_id'), 'partner_delegations', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_partner_delegations_claim_id'), 'partner_delegations', ['claim_id'], unique=False)
    op.create_index(op.f('ix_partner_delegations_partner_id'), 'partner_delegations', ['partner_id'], unique=False)
    op.create_index('ix_partner_delegations_lookup', 'partner_delegations', ['tenant_id', 'claim_id', 'partner_id'], unique=False)

    op.create_table(
        'partner_access_refs',
        sa.Column('access_ref', sa.String(length=128), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('delegation_id', sa.String(length=64), nullable=False),
        sa.Column('claim_id', sa.String(length=64), nullable=False),
        sa.Column('evidence_id', sa.String(length=64), nullable=False),
        sa.Column('partner_id', sa.String(length=64), nullable=False),
        sa.Column('sha256', sa.String(length=64), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('redeemed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('access_ref'),
    )
    op.create_index(op.f('ix_partner_access_refs_tenant_id'), 'partner_access_refs', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_partner_access_refs_delegation_id'), 'partner_access_refs', ['delegation_id'], unique=False)
    op.create_index(op.f('ix_partner_access_refs_claim_id'), 'partner_access_refs', ['claim_id'], unique=False)
    op.create_index(op.f('ix_partner_access_refs_partner_id'), 'partner_access_refs', ['partner_id'], unique=False)
    op.create_index('ix_partner_access_refs_lookup', 'partner_access_refs', ['tenant_id', 'partner_id', 'delegation_id'], unique=False)

    op.create_table(
        'inspection_requests',
        sa.Column('request_id', sa.String(length=64), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('claim_id', sa.String(length=64), nullable=False),
        sa.Column('claim_version', sa.Integer(), nullable=False),
        sa.Column('run_id', sa.String(length=64), nullable=True),
        sa.Column('delegation_id', sa.String(length=64), nullable=False),
        sa.Column('partner_id', sa.String(length=64), nullable=False),
        sa.Column('partner_task_id', sa.String(length=128), nullable=True),
        sa.Column('a2a_state', sa.String(length=32), nullable=False, server_default='submitted'),
        sa.Column('instructions', sa.Text(), nullable=False),
        sa.Column('timeout_seconds', sa.Integer(), nullable=False, server_default='120'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('request_id'),
        sa.UniqueConstraint('tenant_id', 'delegation_id', name='uq_tenant_delegation_request'),
    )
    op.create_index(op.f('ix_inspection_requests_tenant_id'), 'inspection_requests', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_inspection_requests_claim_id'), 'inspection_requests', ['claim_id'], unique=False)
    op.create_index('ix_inspection_requests_task', 'inspection_requests', ['tenant_id', 'partner_id', 'partner_task_id'], unique=False)

    op.create_table(
        'inspection_reports',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('claim_id', sa.String(length=64), nullable=False),
        sa.Column('claim_version', sa.Integer(), nullable=False),
        sa.Column('delegation_id', sa.String(length=64), nullable=False),
        sa.Column('partner_id', sa.String(length=64), nullable=False),
        sa.Column('partner_task_id', sa.String(length=128), nullable=False),
        sa.Column('report_id', sa.String(length=128), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('report_sha256', sa.String(length=64), nullable=False),
        sa.Column('observations', sa.JSON(), nullable=False),
        sa.Column('missing_information', sa.JSON(), nullable=False),
        sa.Column('limitations', sa.JSON(), nullable=False),
        sa.Column('is_late', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'tenant_id',
            'partner_id',
            'partner_task_id',
            'report_id',
            'revision',
            name='uq_a2a_report_dedup',
        ),
    )
    op.create_index(op.f('ix_inspection_reports_tenant_id'), 'inspection_reports', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_inspection_reports_claim_id'), 'inspection_reports', ['claim_id'], unique=False)
    op.create_index(op.f('ix_inspection_reports_delegation_id'), 'inspection_reports', ['delegation_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_inspection_reports_delegation_id'), table_name='inspection_reports')
    op.drop_index(op.f('ix_inspection_reports_claim_id'), table_name='inspection_reports')
    op.drop_index(op.f('ix_inspection_reports_tenant_id'), table_name='inspection_reports')
    op.drop_table('inspection_reports')

    op.drop_index('ix_inspection_requests_task', table_name='inspection_requests')
    op.drop_index(op.f('ix_inspection_requests_claim_id'), table_name='inspection_requests')
    op.drop_index(op.f('ix_inspection_requests_tenant_id'), table_name='inspection_requests')
    op.drop_table('inspection_requests')

    op.drop_index('ix_partner_access_refs_lookup', table_name='partner_access_refs')
    op.drop_index(op.f('ix_partner_access_refs_partner_id'), table_name='partner_access_refs')
    op.drop_index(op.f('ix_partner_access_refs_claim_id'), table_name='partner_access_refs')
    op.drop_index(op.f('ix_partner_access_refs_delegation_id'), table_name='partner_access_refs')
    op.drop_index(op.f('ix_partner_access_refs_tenant_id'), table_name='partner_access_refs')
    op.drop_table('partner_access_refs')

    op.drop_index('ix_partner_delegations_lookup', table_name='partner_delegations')
    op.drop_index(op.f('ix_partner_delegations_partner_id'), table_name='partner_delegations')
    op.drop_index(op.f('ix_partner_delegations_claim_id'), table_name='partner_delegations')
    op.drop_index(op.f('ix_partner_delegations_tenant_id'), table_name='partner_delegations')
    op.drop_table('partner_delegations')
