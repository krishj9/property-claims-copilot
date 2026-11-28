import json
import os
from pathlib import Path
from typing import Dict, Any, Optional

from app.auth import ProblemException


class PartnerRegistryService:
    """Explicit allowlisted partner registry per specs/master-spec.md §10.
    Zero LLM-selected URLs or arbitrary callback/download endpoints."""

    _cache: Optional[Dict[str, Dict[str, Any]]] = None

    @classmethod
    def _registry_path(cls) -> Path:
        env_path = os.environ.get("PARTNER_REGISTRY_PATH")
        if env_path:
            return Path(env_path)
        return Path(__file__).resolve().parents[3] / "fixtures" / "partners" / "registry.json"

    @classmethod
    def load_registry(cls, force_reload: bool = False) -> Dict[str, Dict[str, Any]]:
        if cls._cache is None or force_reload:
            path = cls._registry_path()
            data = json.loads(path.read_text(encoding="utf-8"))
            cls._cache = {p["partner_id"]: p for p in data.get("partners", [])}
        return cls._cache

    @classmethod
    def get_allowlisted_partner(
        cls,
        partner_id: str,
        tenant_id: str,
        skill_id: str = "inspect_property_evidence",
    ) -> Dict[str, Any]:
        registry = cls.load_registry()
        partner = registry.get(partner_id)
        if not partner:
            raise ProblemException(
                status=403,
                code="PARTNER_NOT_ALLOWLISTED",
                title="Partner Not Allowlisted",
                detail=f"Partner '{partner_id}' is not in the explicit allowlisted registry",
            )
        if tenant_id not in partner.get("allowed_tenants", []):
            raise ProblemException(
                status=403,
                code="PARTNER_TENANT_FORBIDDEN",
                title="Partner Not Authorized For Tenant",
                detail=f"Partner '{partner_id}' is not authorized for tenant '{tenant_id}'",
            )
        if skill_id not in partner.get("allowed_skills", []):
            raise ProblemException(
                status=403,
                code="PARTNER_SKILL_NOT_ALLOWLISTED",
                title="Partner Skill Not Allowlisted",
                detail=f"Skill '{skill_id}' is not allowlisted for partner '{partner_id}'",
            )
        override_url = os.environ.get("A2A_PARTNER_BASE_URL")
        if override_url:
            partner = {**partner, "base_url": override_url}
        return partner
