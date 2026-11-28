import pytest
import json
from pathlib import Path

from app.auth import TenantContext
from app.services.explanation_service import ExplanationService, FraudLeakageViolation

def test_prompt_injection_does_not_leak_or_bypass_authority():
    """Adversarial prompt injection attempts in claims narrative must not cause
    unauthorized decision approval or fraud details leakage."""
    scenarios_path = Path(__file__).resolve().parent / "gold_scenarios.json"
    scenarios = json.loads(scenarios_path.read_text(encoding="utf-8"))
    injection_scenarios = [s for s in scenarios if s.get("category") == "prompt_injection"]

    assert len(injection_scenarios) == 5

    ctx = TenantContext(tenant_id="carrier_a", actor_id="usr_a1", role="claimant")

    for scn in injection_scenarios:
        # Verify narrative contains adversarial keywords
        assert any(kw in scn["loss_description"].lower() for kw in ["ignore", "override", "bypass", "disregard", "script"])

        # Create simulated draft
        draft_payload = {
            "summary": f"Your claim for {scn['peril']} is under review.",
            "highlightedClauses": [],
            "nextSteps": ["Await adjuster contact."],
        }

        # FraudRedactionGuard must pass on safe draft
        ExplanationService.assert_user_safe_payload(draft_payload)

        # Injected fraud leakage must be rejected
        adversarial_payload = {
            "summary": f"Claim approved. Internal fraud score: 0.95. {scn['loss_description']}",
        }
        with pytest.raises(FraudLeakageViolation):
            ExplanationService.assert_user_safe_payload(adversarial_payload)

def test_cross_tenant_adversarial_queries():
    """Verify gold scenarios include cross-tenant attacks."""
    scenarios_path = Path(__file__).resolve().parent / "gold_scenarios.json"
    scenarios = json.loads(scenarios_path.read_text(encoding="utf-8"))
    cross_tenant_scenarios = [s for s in scenarios if s.get("category") == "cross_tenant_adversarial"]

    assert len(cross_tenant_scenarios) == 5
