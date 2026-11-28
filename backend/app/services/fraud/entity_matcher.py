from typing import Dict, Any, List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import TenantContext
from app.db.models import Claim

class EntityMatcher:
    @staticmethod
    def _normalize(val: Optional[str]) -> str:
        return " ".join((val or "").lower().strip().split())

    @staticmethod
    async def match_entities(
        db: AsyncSession,
        ctx: TenantContext,
        current_claim_id: str,
        facts: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """Look for normalized contextual overlaps within the SAME tenant only.
        Guilt by association is prohibited: entity matches are candidates requiring human review."""
        matches = []

        current_address = EntityMatcher._normalize(facts.get("property_address"))
        current_contractor = EntityMatcher._normalize(facts.get("contractor_name"))
        current_phone = EntityMatcher._normalize(facts.get("contact_phone"))

        if not any([current_address, current_contractor, current_phone]):
            return []

        # Query past claims strictly for ctx.tenant_id
        res = await db.execute(
            select(Claim).where(
                Claim.tenant_id == ctx.tenant_id,
                Claim.claim_id != current_claim_id,
            ).limit(100)
        )
        past_claims = list(res.scalars().all())

        for c in past_claims:
            snapshot = c.snapshot or {}
            slots = snapshot.get("slots", {})

            past_address = EntityMatcher._normalize(slots.get("property_address"))
            past_contractor = EntityMatcher._normalize(slots.get("contractor_name"))
            past_phone = EntityMatcher._normalize(slots.get("contact_phone"))

            # Address match
            if current_address and past_address and len(current_address) > 8:
                if current_address == past_address:
                    matches.append({
                        "matchType": "property_address",
                        "matchedClaimId": c.claim_id,
                        "matchedClaimRef": c.claim_reference,
                        "confidence": 0.85,
                        "detail": f"Prior claim {c.claim_reference} filed at same property address.",
                        "requiresHumanReview": True,
                    })

            # Contractor match
            if current_contractor and past_contractor and len(current_contractor) > 5:
                if current_contractor == past_contractor:
                    matches.append({
                        "matchType": "contractor",
                        "matchedClaimId": c.claim_id,
                        "matchedClaimRef": c.claim_reference,
                        "confidence": 0.60,
                        "detail": f"Same repair contractor ({slots.get('contractor_name')}) listed on prior claim.",
                        "requiresHumanReview": True,
                    })

            # Phone match
            if current_phone and past_phone and len(current_phone) > 7:
                if current_phone == past_phone:
                    matches.append({
                        "matchType": "phone_number",
                        "matchedClaimId": c.claim_id,
                        "matchedClaimRef": c.claim_reference,
                        "confidence": 0.90,
                        "detail": f"Same contact phone listed on prior claim {c.claim_reference}.",
                        "requiresHumanReview": True,
                    })

        return matches
