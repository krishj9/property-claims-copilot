# Rule: Coverage RAG & Fraud Predictive Analytics

- **Policy grounding**: Resolve governing `carrierId`, `policyId`, version, effective dates, and endorsements BEFORE retrieval. Never mix unrelated policy forms to decide a claim.
- **Mandatory citations**: Every coverage assertion must cite a stable clause ID (`tenant:docVersion:section:page`). Zero-clause retrieval above similarity floor forces `CONTESTED` → human review.
- **Anti-divergence**: Customer-facing resolution summaries must derive strictly from the human-approved assessment and its citation set — never run a second independent retrieval.
- **Fraud ML discipline**: Keep unrelated public datasets separate unless schema/label compatibility is proven. Exclude post-decision leakage fields. Report PR-AUC, prevalence, precision/recall at review capacity, and calibration.
- **No guilt by association**: Missing EXIF, declined geolocation, narrative contradictions, or entity overlaps are contextual signals — never proof of fraud and never grounds for auto-denial.
