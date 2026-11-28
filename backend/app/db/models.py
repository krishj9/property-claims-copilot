from datetime import datetime
from typing import Optional, List, Dict, Any
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy import (
    String,
    Integer,
    BigInteger,
    Float,
    Text,
    Boolean,
    DateTime,
    JSON,
    UniqueConstraint,
    Index,
    func,
)
from pgvector.sqlalchemy import Vector

class Base(DeclarativeBase):
    pass

class Policy(Base):
    __tablename__ = "policies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    policy_id: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    carrier_id: Mapped[str] = mapped_column(String(64), nullable=False)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    effective_to: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    document_ids: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    coverage_details: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

    __table_args__ = (
        UniqueConstraint("tenant_id", "policy_id", "version", name="uq_tenant_policy_version"),
    )

class IntakeSession(Base):
    __tablename__ = "intake_sessions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    actor_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    policy_id: Mapped[str] = mapped_column(String(64), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    state: Mapped[str] = mapped_column(String(32), default="intake", nullable=False) # intake|ready|submitted|expired
    slots: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

class SessionMessage(Base):
    __tablename__ = "session_messages"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    message_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    client_turn_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

    __table_args__ = (
        UniqueConstraint("session_id", "client_turn_id", name="uq_session_client_turn"),
    )

class EvidenceItem(Base):
    __tablename__ = "evidence_items"

    evidence_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    session_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_id: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)
    slot_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="received", nullable=False) # received|scanning|accepted|rejected
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    media_type: Mapped[str] = mapped_column(String(64), nullable=False)
    file_name: Mapped[str] = mapped_column(String(256), nullable=False)
    object_key: Mapped[str] = mapped_column(String(256), nullable=False)
    rejection_reason: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    # Unsubmitted session evidence expires (7 days); cleared when linked to a claim.
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

class Claim(Base):
    __tablename__ = "claims"

    claim_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    actor_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    session_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_reference: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="adjuster_review", nullable=False) # processing|adjuster_review|needs_info|resolved
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    attested_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

    __table_args__ = (
        UniqueConstraint("tenant_id", "session_id", name="uq_tenant_session_claim"),
    )

class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="in_progress", nullable=False) # in_progress|completed
    response_status: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    response_body: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

class OutboxEvent(Base):
    __tablename__ = "outbox_events"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    aggregate_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

class AuditLog(Base):
    __tablename__ = "audit_logs"

    audit_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False) # user|adjuster|system
    claim_id: Mapped[Optional[str]] = mapped_column(String(64), index=True, nullable=True)
    run_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    versions: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    decision: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    override_reason: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

class ClaimResolution(Base):
    __tablename__ = "claim_resolutions"

    claim_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False) # approved|partially_approved|denied
    summary: Mapped[str] = mapped_column(String(1024), nullable=False)
    cited_clauses: Mapped[List[Dict[str, str]]] = mapped_column(JSON, default=list, nullable=False)
    next_steps: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    approved_by: Mapped[str] = mapped_column(String(64), nullable=False)
    claim_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

# ==============================================================================
# Gate 2: Policy Documents, Clauses, Assessments, Drafts, and Checkpoints
# ==============================================================================

class PolicyDocument(Base):
    __tablename__ = "policy_documents"

    doc_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    policy_id: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False)  # declarations|base|endorsement
    precedence_rank: Mapped[int] = mapped_column(Integer, default=10, nullable=False)  # 100 endorsement > 50 dec > 10 base
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    effective_to: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    corpus_version: Mapped[str] = mapped_column(String(32), default="2024.1", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

    __table_args__ = (
        UniqueConstraint("tenant_id", "doc_id", "corpus_version", name="uq_tenant_doc_corpus"),
        Index("ix_policy_documents_lookup", "tenant_id", "policy_id", "policy_version"),
    )

class PolicyClause(Base):
    __tablename__ = "policy_clauses"

    clause_id: Mapped[str] = mapped_column(String(128), primary_key=True)  # {tenant_id}:{doc_version}:{section}:{page}
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    policy_id: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    doc_id: Mapped[str] = mapped_column(String(64), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False)
    section: Mapped[str] = mapped_column(String(64), nullable=False)
    page: Mapped[int] = mapped_column(Integer, nullable=False)
    heading: Mapped[str] = mapped_column(String(256), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    quoted_span_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    overrides_clause_ids: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    embedding: Mapped[Any] = mapped_column(Vector(384).with_variant(JSON, "sqlite"), nullable=True)
    corpus_version: Mapped[str] = mapped_column(String(32), default="2024.1", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

    __table_args__ = (
        Index("ix_policy_clauses_lookup", "tenant_id", "policy_id", "policy_version"),
    )

class CoverageAssessment(Base):
    __tablename__ = "coverage_assessments"

    assessment_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_version: Mapped[int] = mapped_column(Integer, nullable=False)
    run_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    policy_id: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    verdict: Mapped[str] = mapped_column(String(32), nullable=False)  # covered|excluded|partially_covered|insufficient_evidence|contested
    confidence: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    cited_clauses: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    entailment_checks: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    precedence_applied: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    abstention_reason: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    corpus_version: Mapped[str] = mapped_column(String(32), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    retrieval_snapshot: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

    __table_args__ = (
        Index("ix_coverage_assessments_claim", "tenant_id", "claim_id", "claim_version"),
    )

class FraudAssessment(Base):
    __tablename__ = "fraud_assessments"

    assessment_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_version: Mapped[int] = mapped_column(Integer, nullable=False)
    run_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    tabular_score: Mapped[float] = mapped_column(Float, nullable=False)
    calibrated_probability: Mapped[float] = mapped_column(Float, nullable=False)
    risk_band: Mapped[str] = mapped_column(String(32), nullable=False)  # low|moderate|elevated
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    feature_version: Mapped[str] = mapped_column(String(64), nullable=False)
    calibration_version: Mapped[str] = mapped_column(String(64), nullable=False)
    threshold_config: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    signals: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    entity_matches: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    limitations: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

    __table_args__ = (
        Index("ix_fraud_assessments_claim", "tenant_id", "claim_id", "claim_version"),
    )

class ClaimAnalysisDraft(Base):
    __tablename__ = "claim_analysis_drafts"

    draft_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_version: Mapped[int] = mapped_column(Integer, nullable=False)
    coverage_assessment_id: Mapped[str] = mapped_column(String(64), nullable=False)
    recommended_outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    summary: Mapped[str] = mapped_column(String(1024), nullable=False)
    highlighted_clauses: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    full_rationale: Mapped[str] = mapped_column(Text, nullable=False)
    next_steps: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    redaction_verified: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

    __table_args__ = (
        UniqueConstraint("tenant_id", "claim_id", "claim_version", name="uq_tenant_claim_version_draft"),
    )

class WorkflowCheckpoint(Base):
    __tablename__ = "workflow_checkpoints"

    checkpoint_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    run_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_version: Mapped[int] = mapped_column(Integer, nullable=False)
    node_name: Mapped[str] = mapped_column(String(64), nullable=False)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # running|completed|failed_fallback
    state_json: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    token_usage: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

    __table_args__ = (
        Index("ix_workflow_checkpoints_run", "tenant_id", "run_id", "step_index"),
    )


# ==============================================================================
# Gate 3: Partner Delegations, Access References, and A2A Inspection Tables
# ==============================================================================

class PartnerDelegation(Base):
    __tablename__ = "partner_delegations"

    delegation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_version: Mapped[int] = mapped_column(Integer, nullable=False)
    partner_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    evidence_ids: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)  # active|completed|cancelled|expired
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

    __table_args__ = (
        Index("ix_partner_delegations_lookup", "tenant_id", "claim_id", "partner_id"),
    )


class PartnerAccessRef(Base):
    __tablename__ = "partner_access_refs"

    access_ref: Mapped[str] = mapped_column(String(128), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    delegation_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    evidence_id: Mapped[str] = mapped_column(String(64), nullable=False)
    partner_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    redeemed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

    __table_args__ = (
        Index("ix_partner_access_refs_lookup", "tenant_id", "partner_id", "delegation_id"),
    )


class InspectionRequest(Base):
    __tablename__ = "inspection_requests"

    request_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_version: Mapped[int] = mapped_column(Integer, nullable=False)
    run_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    delegation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    partner_id: Mapped[str] = mapped_column(String(64), nullable=False)
    partner_task_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    a2a_state: Mapped[str] = mapped_column(String(32), default="submitted", nullable=False)
    instructions: Mapped[str] = mapped_column(Text, nullable=False)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=120, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

    __table_args__ = (
        UniqueConstraint("tenant_id", "delegation_id", name="uq_tenant_delegation_request"),
        Index("ix_inspection_requests_task", "tenant_id", "partner_id", "partner_task_id"),
    )


class InspectionReport(Base):
    __tablename__ = "inspection_reports"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    claim_version: Mapped[int] = mapped_column(Integer, nullable=False)
    delegation_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    partner_id: Mapped[str] = mapped_column(String(64), nullable=False)
    partner_task_id: Mapped[str] = mapped_column(String(128), nullable=False)
    report_id: Mapped[str] = mapped_column(String(128), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    report_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    observations: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    missing_information: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    limitations: Mapped[List[str]] = mapped_column(JSON, default=list, nullable=False)
    is_late: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=func.now())

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "partner_id",
            "partner_task_id",
            "report_id",
            "revision",
            name="uq_a2a_report_dedup",
        ),
    )
