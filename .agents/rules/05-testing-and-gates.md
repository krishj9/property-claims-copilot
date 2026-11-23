# Rule: Testing, Evals & Delivery Gates

- Never claim a test, eval, or codegen step passed unless the command was actually executed and its output recorded in `specs/gates.md`.
- Every PR must pass unit tests, OpenAPI validation, and the fast eval slice (including prompt-injection and cross-tenant isolation tests).
- All customer-facing adjudication outcomes require human approval in tests and runtime; any test where automation publishes a customer decision without human approval is a P0 failure.
- Record all prompt versions, model IDs, policy corpus versions, fraud model versions, and routing config versions in the append-only audit table.
