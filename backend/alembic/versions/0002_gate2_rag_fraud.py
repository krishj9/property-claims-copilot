"""gate 2 schema: rag, fraud baselines, and workflow checkpoints

Revision ID: 0002_gate2_rag_fraud
Revises: 0001_milestone1
Create Date: 2026-11-28 12:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector


# revision identifiers, used by Alembic.
revision: str = '0002_gate2_rag_fraud'
down_revision: Union[str, Sequence[str], None] = '0001_milestone1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Attempt to enable pgvector extension if running on PostgreSQL
    bind = op.get_bind()
    if bind and bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector;")

    # 1. Policy Documents
    op.create_table(
        'policy_documents',
        sa.Column('doc_id', sa.String(length=64), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('policy_id', sa.String(length=64), nullable=False),
        sa.Column('policy_version', sa.String(length=32), nullable=False),
        sa.Column('doc_type', sa.String(length=32), nullable=False),
        sa.Column('precedence_rank', sa.Integer(), nullable=False, server_default='10'),
        sa.Column('effective_from', sa.DateTime(timezone=True), nullable=False),
        sa.Column('effective_to', sa.DateTime(timezone=True), nullable=False),
        sa.Column('sha256', sa.String(length=64), nullable=False),
        sa.Column('corpus_version', sa.String(length=32), nullable=False, server_default='2024.1'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('doc_id'),
        sa.UniqueConstraint('tenant_id', 'doc_id', 'corpus_version', name='uq_tenant_doc_corpus')
    )
    op.create_index(op.f('ix_policy_documents_tenant_id'), 'policy_documents', ['tenant_id'], unique=False)
    op.create_index('ix_policy_documents_lookup', 'policy_documents', ['tenant_id', 'policy_id', 'policy_version'], unique=False)

    # 2. Policy Clauses
    op.create_table(
        'policy_clauses',
        sa.Column('clause_id', sa.String(length=128), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('policy_id', sa.String(length=64), nullable=False),
        sa.Column('policy_version', sa.String(length=32), nullable=False),
        sa.Column('doc_id', sa.String(length=64), nullable=False),
        sa.Column('doc_type', sa.String(length=32), nullable=False),
        sa.Column('section', sa.String(length=64), nullable=False),
        sa.Column('page', sa.Integer(), nullable=False),
        sa.Column('heading', sa.String(length=256), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('quoted_span_hash', sa.String(length=64), nullable=False),
        sa.Column('overrides_clause_ids', sa.JSON(), nullable=False),
        sa.Column('embedding', Vector(384).with_variant(sa.JSON(), 'sqlite'), nullable=True),
        sa.Column('corpus_version', sa.String(length=32), nullable=False, server_default='2024.1'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('clause_id')
    )
    op.create_index(op.f('ix_policy_clauses_tenant_id'), 'policy_clauses', ['tenant_id'], unique=False)
    op.create_index('ix_policy_clauses_lookup', 'policy_clauses', ['tenant_id', 'policy_id', 'policy_version'], unique=False)

    # 3. Coverage Assessments
    op.create_table(
        'coverage_assessments',
        sa.Column('assessment_id', sa.String(length=64), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('claim_id', sa.String(length=64), nullable=False),
        sa.Column('claim_version', sa.Integer(), nullable=False),
        sa.Column('run_id', sa.String(length=64), nullable=True),
        sa.Column('policy_id', sa.String(length=64), nullable=False),
        sa.Column('policy_version', sa.String(length=32), nullable=False),
        sa.Column('verdict', sa.String(length=32), nullable=False),
        sa.Column('confidence', sa.Float(), nullable=False, server_default='1.0'),
        sa.Column('cited_clauses', sa.JSON(), nullable=False),
        sa.Column('entailment_checks', sa.JSON(), nullable=False),
        sa.Column('precedence_applied', sa.JSON(), nullable=False),
        sa.Column('abstention_reason', sa.String(length=256), nullable=True),
        sa.Column('corpus_version', sa.String(length=32), nullable=False),
        sa.Column('model_version', sa.String(length=64), nullable=False),
        sa.Column('prompt_hash', sa.String(length=64), nullable=False),
        sa.Column('retrieval_snapshot', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('assessment_id')
    )
    op.create_index(op.f('ix_coverage_assessments_tenant_id'), 'coverage_assessments', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_coverage_assessments_claim_id'), 'coverage_assessments', ['claim_id'], unique=False)
    op.create_index('ix_coverage_assessments_claim', 'coverage_assessments', ['tenant_id', 'claim_id', 'claim_version'], unique=False)

    # 4. Fraud Assessments
    op.create_table(
        'fraud_assessments',
        sa.Column('assessment_id', sa.String(length=64), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('claim_id', sa.String(length=64), nullable=False),
        sa.Column('claim_version', sa.Integer(), nullable=False),
        sa.Column('run_id', sa.String(length=64), nullable=True),
        sa.Column('tabular_score', sa.Float(), nullable=False),
        sa.Column('calibrated_probability', sa.Float(), nullable=False),
        sa.Column('risk_band', sa.String(length=32), nullable=False),
        sa.Column('model_version', sa.String(length=64), nullable=False),
        sa.Column('feature_version', sa.String(length=64), nullable=False),
        sa.Column('calibration_version', sa.String(length=64), nullable=False),
        sa.Column('threshold_config', sa.JSON(), nullable=False),
        sa.Column('signals', sa.JSON(), nullable=False),
        sa.Column('entity_matches', sa.JSON(), nullable=False),
        sa.Column('limitations', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('assessment_id')
    )
    op.create_index(op.f('ix_fraud_assessments_tenant_id'), 'fraud_assessments', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_fraud_assessments_claim_id'), 'fraud_assessments', ['claim_id'], unique=False)
    op.create_index('ix_fraud_assessments_claim', 'fraud_assessments', ['tenant_id', 'claim_id', 'claim_version'], unique=False)

    # 5. Claim Analysis Drafts
    op.create_table(
        'claim_analysis_drafts',
        sa.Column('draft_id', sa.String(length=64), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('claim_id', sa.String(length=64), nullable=False),
        sa.Column('claim_version', sa.Integer(), nullable=False),
        sa.Column('coverage_assessment_id', sa.String(length=64), nullable=False),
        sa.Column('recommended_outcome', sa.String(length=32), nullable=False),
        sa.Column('summary', sa.String(length=1024), nullable=False),
        sa.Column('highlighted_clauses', sa.JSON(), nullable=False),
        sa.Column('full_rationale', sa.Text(), nullable=False),
        sa.Column('next_steps', sa.JSON(), nullable=False),
        sa.Column('redaction_verified', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('draft_id'),
        sa.UniqueConstraint('tenant_id', 'claim_id', 'claim_version', name='uq_tenant_claim_version_draft')
    )
    op.create_index(op.f('ix_claim_analysis_drafts_tenant_id'), 'claim_analysis_drafts', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_claim_analysis_drafts_claim_id'), 'claim_analysis_drafts', ['claim_id'], unique=False)

    # 6. Workflow Checkpoints
    op.create_table(
        'workflow_checkpoints',
        sa.Column('checkpoint_id', sa.String(length=64), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('run_id', sa.String(length=64), nullable=False),
        sa.Column('claim_id', sa.String(length=64), nullable=False),
        sa.Column('claim_version', sa.Integer(), nullable=False),
        sa.Column('node_name', sa.String(length=64), nullable=False),
        sa.Column('step_index', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('state_json', sa.JSON(), nullable=False),
        sa.Column('retry_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('latency_ms', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('token_usage', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('checkpoint_id')
    )
    op.create_index(op.f('ix_workflow_checkpoints_tenant_id'), 'workflow_checkpoints', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_workflow_checkpoints_claim_id'), 'workflow_checkpoints', ['claim_id'], unique=False)
    op.create_index(op.f('ix_workflow_checkpoints_run_id'), 'workflow_checkpoints', ['run_id'], unique=False)
    op.create_index('ix_workflow_checkpoints_run', 'workflow_checkpoints', ['tenant_id', 'run_id', 'step_index'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_workflow_checkpoints_run', table_name='workflow_checkpoints')
    op.drop_index(op.f('ix_workflow_checkpoints_run_id'), table_name='workflow_checkpoints')
    op.drop_index(op.f('ix_workflow_checkpoints_claim_id'), table_name='workflow_checkpoints')
    op.drop_index(op.f('ix_workflow_checkpoints_tenant_id'), table_name='workflow_checkpoints')
    op.drop_table('workflow_checkpoints')

    op.drop_index(op.f('ix_claim_analysis_drafts_claim_id'), table_name='claim_analysis_drafts')
    op.drop_index(op.f('ix_claim_analysis_drafts_tenant_id'), table_name='claim_analysis_drafts')
    op.drop_table('claim_analysis_drafts')

    op.drop_index('ix_fraud_assessments_claim', table_name='fraud_assessments')
    op.drop_index(op.f('ix_fraud_assessments_claim_id'), table_name='fraud_assessments')
    op.drop_index(op.f('ix_fraud_assessments_tenant_id'), table_name='fraud_assessments')
    op.drop_table('fraud_assessments')

    op.drop_index('ix_coverage_assessments_claim', table_name='coverage_assessments')
    op.drop_index(op.f('ix_coverage_assessments_claim_id'), table_name='coverage_assessments')
    op.drop_index(op.f('ix_coverage_assessments_tenant_id'), table_name='coverage_assessments')
    op.drop_table('coverage_assessments')

    op.drop_index('ix_policy_clauses_lookup', table_name='policy_clauses')
    op.drop_index(op.f('ix_policy_clauses_tenant_id'), table_name='policy_clauses')
    op.drop_table('policy_clauses')

    op.drop_index('ix_policy_documents_lookup', table_name='policy_documents')
    op.drop_index(op.f('ix_policy_documents_tenant_id'), table_name='policy_documents')
    op.drop_table('policy_documents')
