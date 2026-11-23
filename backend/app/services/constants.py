"""Shared domain constants (single source for slot / retention rules)."""

# Evidence slots that must have an accepted file before a claim can be submitted.
REQUIRED_EVIDENCE_SLOTS = ["damage_photo"]

# Unsubmitted session evidence expires after 7 days (demo setting, master spec section 4).
EVIDENCE_TTL_DAYS = 7

CLAIM_OUTCOMES = ("approved", "partially_approved", "denied")
