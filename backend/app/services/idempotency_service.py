"""Idempotency for every mutating endpoint (master spec section 5).

Protocol
1. ``acquire`` inserts an ``in_progress`` key row and COMMITS it immediately, so a
   concurrent request with the same key sees it (-> 409 SUBMISSION_IN_PROGRESS) and the
   primary key makes the race safe on Postgres and SQLite.
2. The operation runs without committing (flush only).
3. The operation's writes and the completed key (status + response body) are committed
   together in ONE transaction.
4. On any failure the transaction rolls back and the in_progress key is released so the
   client may repair the request and retry with the same key.
5. A crashed worker's in_progress row expires after ``LEASE_SECONDS``.

Keys are always scoped by (tenant_id, actor_id, key) taken from the validated JWT.
"""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import ProblemException, TenantContext
from app.db.models import IdempotencyKey

LEASE_SECONDS = 120

Result = Tuple[Dict[str, Any], int]


def fingerprint(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _conflict() -> ProblemException:
    return ProblemException(
        status=409,
        code="IDEMPOTENCY_CONFLICT",
        title="Idempotency Conflict",
        detail="The Idempotency-Key was already used with a different request.",
    )


def _in_progress() -> ProblemException:
    return ProblemException(
        status=409,
        code="SUBMISSION_IN_PROGRESS",
        title="Submission In Progress",
        detail="This operation is currently being processed. Retry shortly.",
        headers={"Retry-After": "2"},
    )


async def _load(db: AsyncSession, ctx: TenantContext, key: str) -> Optional[IdempotencyKey]:
    res = await db.execute(
        select(IdempotencyKey)
        .where(
            IdempotencyKey.tenant_id == ctx.tenant_id,
            IdempotencyKey.actor_id == ctx.actor_id,
            IdempotencyKey.key == key,
        )
        .execution_options(populate_existing=True)
    )
    return res.scalars().first()


def _is_stale(row: IdempotencyKey) -> bool:
    created = row.created_at
    if created is None:
        return False
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - created > timedelta(seconds=LEASE_SECONDS)


def _evaluate(row: IdempotencyKey, fp: str) -> Result:
    if row.request_sha256 != fp:
        raise _conflict()
    if row.status == "completed":
        return row.response_body, row.response_status
    raise _in_progress()


async def acquire(
    db: AsyncSession, ctx: TenantContext, key: str, fp: str
) -> Optional[Result]:
    """Return None when the key was newly acquired, or the stored (body, status) for a replay."""
    row = await _load(db, ctx, key)
    if row is not None and row.status == "in_progress" and _is_stale(row):
        await db.delete(row)
        await db.commit()
        row = None
    if row is not None:
        return _evaluate(row, fp)

    db.add(
        IdempotencyKey(
            tenant_id=ctx.tenant_id,
            actor_id=ctx.actor_id,
            key=key,
            request_sha256=fp,
            status="in_progress",
        )
    )
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        row = await _load(db, ctx, key)
        if row is None:
            raise
        return _evaluate(row, fp)
    return None


async def release(db: AsyncSession, ctx: TenantContext, key: str) -> None:
    await db.execute(
        delete(IdempotencyKey).where(
            IdempotencyKey.tenant_id == ctx.tenant_id,
            IdempotencyKey.actor_id == ctx.actor_id,
            IdempotencyKey.key == key,
            IdempotencyKey.status == "in_progress",
        )
    )
    await db.commit()


async def run(
    db: AsyncSession,
    ctx: TenantContext,
    key: str,
    fp: str,
    fn: Callable[[], Awaitable[Result]],
    replay_status: Optional[int] = None,
) -> Result:
    """Run ``fn`` exactly once per (tenant, actor, key). ``fn`` must not commit."""
    replay = await acquire(db, ctx, key, fp)
    if replay is not None:
        body, status = replay
        return body, (replay_status or status)
    try:
        body, status = await fn()
        row = await _load(db, ctx, key)
        row.status = "completed"
        row.response_status = status
        row.response_body = body
        await db.commit()
        return body, status
    except BaseException:
        await db.rollback()
        await release(db, ctx, key)
        raise


async def purge_expired_keys(
    db: AsyncSession, retention_days: int = 30, now: Optional[datetime] = None
) -> int:
    """Purge idempotency keys older than retention_days (30d demo default).
    Permanent session uniqueness on claims (UNIQUE(tenant_id, session_id)) remains enforced."""
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=retention_days)
    res = await db.execute(delete(IdempotencyKey).where(IdempotencyKey.created_at < cutoff))
    await db.commit()
    return res.rowcount or 0


class IdempotencyService:
    """Namespace wrapper so callers can write ``IdempotencyService.run(...)``."""

    fingerprint = staticmethod(fingerprint)
    acquire = staticmethod(acquire)
    release = staticmethod(release)
    run = staticmethod(run)
    purge_expired_keys = staticmethod(purge_expired_keys)
    LEASE_SECONDS = LEASE_SECONDS
