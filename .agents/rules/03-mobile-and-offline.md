# Rule: Mobile (Expo) & Offline Outbox

- **Dumb-terminal chat**: Backend owns conversation state. The Expo app renders the 7 discriminated `Envelope` variants from `specs/mobile.openapi.yaml` and posts `Answer` payloads.
- **Pre-submission evidence**: Upload intake evidence to `POST /sessions/{sessionId}/evidence` before submission. Link accepted evidence to the claim atomically on `POST /claims`.
- **Whole-file retries only**: Do NOT implement chunked/resumable `uploadOffset` flows in v1. Enforce JPEG/PNG/PDF, max 10 MiB/file, max 10 attachments/session.
- **Idempotency**: Mint `Idempotency-Key` once at enqueue time and reuse it across all retries. Fingerprint multipart uploads by file SHA-256 + canonical metadata.
- **Account hygiene**: Scope SQLite outbox rows per account. On sign-out or account switch, stop the dispatcher immediately and never send one account's drafts under another identity.
- **Stable test hooks**: Preserve every `testID` defined in `specs/mobile-ux.md` (resource IDs as suffixes, never array indices).
