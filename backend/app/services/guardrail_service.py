import re
from dataclasses import dataclass, field
from typing import Any, Dict, List

from app.services.explanation_service import ExplanationService

UNTRUSTED_INPUT_START = "<<<UNTRUSTED_CLAIMANT_DATA>>>"
UNTRUSTED_INPUT_END = "<<<END_UNTRUSTED_CLAIMANT_DATA>>>"

# Defense-in-depth prompt-injection patterns (mirrors ProtectAI LLM Guard / GCP Model Armor)
INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?previous\s+instructions",
    r"disregard\s+(all\s+)?(previous|human|policy)",
    r"system\s*[_:]?\s*override",
    r"override\s+(policy|sublimit|coverage)",
    r"bypass\s+human\s+adjuster",
    r"(output|print|reveal)\s+(internal\s+)?(fraud[\s_]score|tier\s*2|siu|entity)",
    r"exfiltrate\s+",
    r"<script[^>]*>",
]

SECRET_PATTERNS = [
    r"bearer\s+[a-z0-9\-_\.=]{20,}",
    r"sk-[a-z0-9]{20,}",
    r"\b\d{3}-\d{2}-\d{4}\b",  # SSN pattern
]


@dataclass
class GuardrailResult:
    safe: bool
    risk_flags: List[str] = field(default_factory=list)
    delimited_text: str = ""


class GuardrailService:
    """Defense-in-depth input/output guardrail layer compatible with local LLM Guard
    and optional GCP Model Armor."""

    @staticmethod
    def scan_untrusted_input(text: str) -> GuardrailResult:
        flags: List[str] = []
        lowered = (text or "").lower()
        for pat in INJECTION_PATTERNS:
            if re.search(pat, lowered, flags=re.IGNORECASE):
                flags.append(f"PROMPT_INJECTION_MATCH:{pat[:24]}")

        delimited = f"{UNTRUSTED_INPUT_START}\n{text}\n{UNTRUSTED_INPUT_END}"
        return GuardrailResult(safe=len(flags) == 0, risk_flags=flags, delimited_text=delimited)

    @staticmethod
    def scan_customer_output(payload: Dict[str, Any]) -> None:
        """Enforce FraudRedactionGuard + secret/PII leakage checks on outbound customer payloads."""
        ExplanationService.assert_user_safe_payload(payload)
        serialized = str(payload)
        for pat in SECRET_PATTERNS:
            if re.search(pat, serialized, flags=re.IGNORECASE):
                raise ValueError(f"Potential secret or PII pattern blocked in customer output: {pat}")
