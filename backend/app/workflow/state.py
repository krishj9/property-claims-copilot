from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field

class ClaimWorkflowState(BaseModel):
    tenant_id: str
    actor_id: str
    claim_id: str
    claim_version: int = 1
    run_id: str
    step_index: int = 0
    policy_id: Optional[str] = None
    policy_version: Optional[str] = None

    raw_snapshot: Dict[str, Any] = Field(default_factory=dict)
    extracted_facts: Dict[str, Any] = Field(default_factory=dict)
    retrieved_clauses: List[Dict[str, Any]] = Field(default_factory=list)
    retrieval_snapshot: Dict[str, Any] = Field(default_factory=dict)

    coverage_assessment: Optional[Dict[str, Any]] = None
    fraud_assessment: Optional[Dict[str, Any]] = None
    customer_draft: Optional[Dict[str, Any]] = None

    triage_route: str = "adjuster_review"  # adjuster_review | needs_info | awaiting_partner | human_fallback
    triage_dimensions: Dict[str, Any] = Field(default_factory=dict)
    inspection_report_ids: List[str] = Field(default_factory=list)

    errors: List[str] = Field(default_factory=list)
    retry_counts: Dict[str, int] = Field(default_factory=dict)
