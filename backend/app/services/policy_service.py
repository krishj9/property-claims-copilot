import json
from pathlib import Path
from datetime import datetime
from typing import List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Policy
from app.auth import ProblemException

class PolicyService:
    @staticmethod
    async def list_policies(db: AsyncSession, tenant_id: str) -> List[Policy]:
        result = await db.execute(
            select(Policy).where(Policy.tenant_id == tenant_id)
        )
        return list(result.scalars().all())

    @staticmethod
    async def get_policy(db: AsyncSession, tenant_id: str, policy_id: str) -> Policy:
        result = await db.execute(
            select(Policy).where(
                Policy.tenant_id == tenant_id,
                Policy.policy_id == policy_id,
            )
        )
        policy = result.scalars().first()
        if not policy:
            raise ProblemException(
                status=404,
                code="POLICY_NOT_FOUND",
                title="Policy Not Found",
                detail=f"Policy {policy_id} does not exist for this carrier",
            )
        return policy

    @staticmethod
    async def seed_from_fixture(db: AsyncSession, fixture_path: str):
        path = Path(fixture_path)
        if not path.exists():
            return
        data = json.loads(path.read_text())
        tenant_id = data["tenant_id"]
        for p in data.get("policies", []):
            existing = await db.execute(
                select(Policy).where(
                    Policy.tenant_id == tenant_id,
                    Policy.policy_id == p["policy_id"],
                    Policy.version == p["version"],
                )
            )
            if not existing.scalars().first():
                eff_from = datetime.fromisoformat(p["effective_from"].replace("Z", "+00:00"))
                eff_to = datetime.fromisoformat(p["effective_to"].replace("Z", "+00:00"))
                policy = Policy(
                    tenant_id=tenant_id,
                    policy_id=p["policy_id"],
                    version=p["version"],
                    carrier_id=p["carrier_id"],
                    effective_from=eff_from,
                    effective_to=eff_to,
                    document_ids=p.get("document_ids", []),
                    coverage_details=p.get("coverage", {}),
                )
                db.add(policy)
        await db.commit()
