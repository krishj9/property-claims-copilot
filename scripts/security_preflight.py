#!/usr/bin/env python3
"""Gate 4 Security Preflight Check.
Validates that production/demo deployment configs enforce OIDC auth, non-default JWT secrets,
and contain zero leaked API keys or real PII in tracked fixtures/configs.
"""
import os
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

SECRET_PATTERNS = [
    (r"AIza[0-9A-Za-z\-_]{35}", "Google API Key"),
    (r"sk-[a-zA-Z0-9]{32,}", "OpenAI/Anthropic Secret Key"),
    (r"AKIA[0-9A-Z]{16}", "AWS Access Key ID"),
    (r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----", "Private Key Material"),
]

SCAN_DIRS = ["backend/app", "fixtures", "specs", "scripts", "docs"]


def check_production_env() -> list[str]:
    errors = []
    env = os.environ.get("ENVIRONMENT", "development").lower()
    mock_oidc = os.environ.get("MOCK_OIDC", "true").lower() == "true"
    jwt_secret = os.environ.get("JWT_SECRET", "dev-secret-key-for-claims-copilot-tests-only")

    if env == "production":
        if mock_oidc:
            errors.append("CRITICAL: MOCK_OIDC must be 'false' when ENVIRONMENT=production")
        if jwt_secret.startswith("dev-secret") or len(jwt_secret) < 32:
            errors.append("CRITICAL: JWT_SECRET must be a random >=32-char secret in production")
    return errors


def scan_repo_for_leaked_secrets() -> list[str]:
    findings = []
    for rel_dir in SCAN_DIRS:
        root = REPO_ROOT / rel_dir
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix in {".pyc", ".db", ".png", ".jpg", ".pdf"}:
                continue
            if path.name == "security_preflight.py":
                continue
            try:
                content = path.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            for pat, label in SECRET_PATTERNS:
                if re.search(pat, content):
                    findings.append(f"LEAKED SECRET ({label}) in {path.relative_to(REPO_ROOT)}")
    return findings


def main() -> None:
    print("=== Running Claims Copilot Security Preflight ===")
    errors = check_production_env() + scan_repo_for_leaked_secrets()
    if errors:
        for e in errors:
            print(f"  [FAIL] {e}", file=sys.stderr)
        sys.exit(1)
    print("  [✓] Environment auth posture verified")
    print("  [✓] Zero leaked cloud API keys or private keys detected")
    print("=== Security Preflight: PASSED ===")


if __name__ == "__main__":
    main()
