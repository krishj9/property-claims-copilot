from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

A2A_PROTOCOL_VERSION = "0.2.1"

A2ATaskState = Literal[
    "submitted",
    "working",
    "input-required",
    "auth-required",
    "completed",
    "failed",
    "canceled",
]


class DelegatedEvidenceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evidenceId: str = Field(min_length=1)
    accessReference: str = Field(min_length=1)
    expiresAt: str
    sha256: str


class InspectionRequestPayload(BaseModel):
    """Strict requestSchema matching specs/a2a-partner-contract.json (v2.2.0)."""
    model_config = ConfigDict(extra="forbid")
    delegationId: str = Field(min_length=1)
    schemaVersion: Literal["2.2.0"] = "2.2.0"
    claimReference: str = Field(min_length=1)
    claimRevision: str = Field(min_length=1)
    instructions: str = Field(max_length=4000)
    evidence: List[DelegatedEvidenceRef]


class InspectionObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    evidenceIds: List[str]


class InspectionReportPayload(BaseModel):
    """Strict reportSchema matching specs/a2a-partner-contract.json (v2.2.0)."""
    model_config = ConfigDict(extra="forbid")
    reportId: str = Field(min_length=1)
    schemaVersion: Literal["2.2.0"] = "2.2.0"
    delegationId: str = Field(min_length=1)
    claimRevision: str = Field(min_length=1)
    revision: int = Field(ge=1)
    observations: List[InspectionObservation]
    missingInformation: List[str]
    limitations: List[str]
    createdAt: str


class A2AArtifact(BaseModel):
    name: str
    mimeType: str
    data: Any


class A2ATask(BaseModel):
    id: str
    state: A2ATaskState
    message: Optional[str] = None
    artifacts: List[A2AArtifact] = Field(default_factory=list)
