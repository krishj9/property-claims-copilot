from typing import List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


# --- 1. get_policy_snapshot ---
class GetPolicySnapshotInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policyId: str = Field(min_length=1)


class GetPolicySnapshotOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policyId: str = Field(min_length=1)
    version: str = Field(min_length=1)
    carrierId: str = Field(min_length=1)
    effectiveFrom: str
    effectiveTo: str
    documentIds: List[str]


# --- 2. search_policy_clauses ---
class SearchPolicyClausesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policyId: str = Field(min_length=1)
    policyVersion: str = Field(min_length=1)
    query: str = Field(max_length=2000)
    limit: int = Field(default=10, ge=1, le=20)


class PolicyClauseHit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    clauseId: str
    documentVersion: str
    page: int
    text: str


class SearchPolicyClausesOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    clauses: List[PolicyClauseHit]


# --- 3. get_claim_evidence ---
class GetClaimEvidenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claimId: str = Field(min_length=1)


class ClaimEvidenceMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evidenceId: str = Field(min_length=1)
    status: Literal["received", "scanning", "accepted", "rejected"]
    sha256: Optional[str] = None
    mediaType: Optional[str] = None
    fileName: Optional[str] = None


class GetClaimEvidenceOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: List[ClaimEvidenceMetadata]


# --- 4. screen_claim_fraud ---
class ScreenClaimFraudInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claimId: str = Field(min_length=1)
    claimVersion: str = Field(min_length=1)


class FraudSignalMCP(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str
    evidenceIds: List[str]


class ScreenClaimFraudOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessmentId: str = Field(min_length=1)
    claimId: str = Field(min_length=1)
    version: str = Field(min_length=1)
    signals: List[FraudSignalMCP]
    limitations: List[str]
