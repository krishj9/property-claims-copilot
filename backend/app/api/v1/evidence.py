import hashlib
import json
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, Header, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import ProblemException, TenantContext, get_current_tenant_context
from app.config import get_settings
from app.db.session import get_db
from app.services.evidence_service import EvidenceService
from app.services.idempotency_service import IdempotencyService

router = APIRouter(tags=["evidence"])


class EvidenceMetadata(BaseModel):
    slotId: str = Field(min_length=1, max_length=64)
    sha256: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    source: Literal["camera", "gallery", "files"]
    capturedAt: Optional[str] = None


def _parse_metadata(metadata_raw: str) -> EvidenceMetadata:
    try:
        return EvidenceMetadata(**json.loads(metadata_raw))
    except Exception:
        raise ProblemException(
            status=422,
            code="INVALID_METADATA",
            title="Invalid Metadata",
            detail="metadata must be JSON with slotId, sha256 (64 hex), and source",
        )


async def _read_bounded(file: UploadFile) -> bytes:
    # Never buffer more than limit + 1 bytes; the service rejects > limit with 413.
    return await file.read(get_settings().max_file_size_bytes + 1)


def _fingerprint(op: str, target_id: str, content: bytes, file: UploadFile, meta: EvidenceMetadata) -> str:
    # Multipart fingerprint = file SHA-256 + canonical metadata (Rule 03).
    return IdempotencyService.fingerprint(
        {
            "op": op,
            "target": target_id,
            "fileSha256": hashlib.sha256(content).hexdigest(),
            "contentType": file.content_type,
            "slotId": meta.slotId,
            "sha256": meta.sha256.lower(),
            "source": meta.source,
            "capturedAt": meta.capturedAt,
        }
    )


@router.post("/sessions/{session_id}/evidence", status_code=201)
async def upload_session_evidence(
    session_id: str,
    file: UploadFile = File(...),
    metadata: str = Form(...),
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16),
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    meta = _parse_metadata(metadata)
    content = await _read_bounded(file)
    fp = _fingerprint("upload_session_evidence", session_id, content, file, meta)

    async def work():
        body = await EvidenceService.upload_session_evidence(
            db=db,
            ctx=ctx,
            session_id=session_id,
            content=content,
            filename=file.filename,
            content_type=file.content_type,
            slot_id=meta.slotId,
            sha256=meta.sha256,
        )
        return body, 201

    body, status = await IdempotencyService.run(db, ctx, idempotency_key, fp, work)
    return JSONResponse(status_code=status, content=body)


@router.get("/sessions/{session_id}/evidence/{evidence_id}")
async def get_session_evidence(
    session_id: str,
    evidence_id: str,
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    return await EvidenceService.get_session_evidence(db, ctx, session_id, evidence_id)


@router.post("/claims/{claim_id}/evidence", status_code=201)
async def upload_claim_evidence(
    claim_id: str,
    file: UploadFile = File(...),
    metadata: str = Form(...),
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16),
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    meta = _parse_metadata(metadata)
    content = await _read_bounded(file)
    fp = _fingerprint("upload_claim_evidence", claim_id, content, file, meta)

    async def work():
        body = await EvidenceService.upload_claim_evidence(
            db=db,
            ctx=ctx,
            claim_id=claim_id,
            content=content,
            filename=file.filename,
            content_type=file.content_type,
            slot_id=meta.slotId,
            sha256=meta.sha256,
        )
        return body, 201

    body, status = await IdempotencyService.run(db, ctx, idempotency_key, fp, work)
    return JSONResponse(status_code=status, content=body)


@router.get("/claims/{claim_id}/evidence/{evidence_id}")
async def get_claim_evidence(
    claim_id: str,
    evidence_id: str,
    ctx: TenantContext = Depends(get_current_tenant_context),
    db: AsyncSession = Depends(get_db),
):
    return await EvidenceService.get_claim_evidence(db, ctx, claim_id, evidence_id)
