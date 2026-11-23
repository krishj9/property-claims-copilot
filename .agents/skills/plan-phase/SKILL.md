---
name: plan-phase
description: Use when starting a new delivery phase (Gate 0 through Gate 4) to break requirements from specs/master-spec.md into concrete, testable tasks in specs/TASKS.md. Do not use for writing production code.
---

# Skill: Plan Phase (Planner Agent)

## Objective
Translate the next phase of `specs/master-spec.md` into an unambiguous, small-batch task list with explicit acceptance criteria and gate checks.

## Steps
1. Read `specs/master-spec.md` (§12 Delivery Gates) and `specs/gates.md` to confirm the previous phase gate is **GREEN**. If not, stop and report blockers.
2. Identify every requirement in the target phase across backend, mobile, RAG/ML, MCP/A2A, and evals.
3. Decompose work into atomic tasks (each completable in 1 PR, touching ≤ 5–8 files where possible) and write them to `specs/TASKS.md` with:
   - Task ID (e.g., `P1-01`)
   - Target owner role (`Builder`, `Tester`, `Deployer`)
   - Spec section reference (e.g., `master-spec §5`)
   - Concrete verification command(s)
4. Flag any unresolved spec ambiguities in `specs/questions.md` instead of guessing.
5. Produce a brief handoff summary listing which tasks can run in parallel (Antigravity New Worktree Mode) vs. sequentially.
