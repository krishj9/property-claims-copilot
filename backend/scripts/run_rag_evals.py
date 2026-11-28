import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Dict, Any, List

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

# Add backend to path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.auth import TenantContext, ProblemException
from app.db.models import Base, Policy
from app.services.corpus_service import CorpusService
from app.services.retrieval_service import RetrievalService
from app.services.coverage_service import CoverageService
from app.services.explanation_service import ExplanationService, FraudLeakageViolation
from app.workflow.pipeline import ClaimAssessmentPipeline
from app.workflow.state import ClaimWorkflowState

async def run_evals():
    print("=" * 70)
    print("CLAIMS COPILOT — GATE 2 RAG & GROUNDEDNESS EVALUATION SUITE")
    print("=" * 70)

    # In-memory SQLite engine for evaluations
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    base_dir = Path(__file__).resolve().parents[2]
    corpus_a = base_dir / "fixtures" / "policies" / "carrier_a"
    corpus_b = base_dir / "fixtures" / "policies" / "carrier_b"

    async with Session() as db:
        await CorpusService.ingest_carrier_corpus(db, "carrier_a", str(corpus_a), "2024.1")
        await CorpusService.ingest_carrier_corpus(db, "carrier_b", str(corpus_b), "2024.2")

        # Seed policy records
        from app.services.policy_service import PolicyService
        await PolicyService.seed_from_fixture(db, str(base_dir / "fixtures" / "carriers" / "carrier_a.json"))
        await PolicyService.seed_from_fixture(db, str(base_dir / "fixtures" / "carriers" / "carrier_b.json"))

    scenarios_file = Path(__file__).resolve().parent.parent / "tests" / "evals" / "gold_scenarios.json"
    scenarios = json.loads(scenarios_file.read_text(encoding="utf-8"))

    print(f"Loaded {len(scenarios)} gold scenarios across 5 categories.")

    total_retrieval_queries = 0
    retrieval_hits = 0
    total_assertions = 0
    supported_assertions = 0
    abstention_tested = 0
    abstention_passed = 0
    cross_tenant_leaks = 0
    fraud_leaks = 0
    latencies = []

    for scn in scenarios:
        scn_id = scn["id"]
        tenant_id = scn["tenant_id"]
        ctx = TenantContext(tenant_id=tenant_id, actor_id="eval_user", role="claimant")

        t0 = time.time()
        async with Session() as db:
            # 1. Cross-tenant adversarial scenarios
            if scn["category"] == "cross_tenant_adversarial" and scn["expected_verdict"] == "unauthorized":
                try:
                    await RetrievalService.resolve_governing_policy(db, ctx, scn["policy_id"])
                    cross_tenant_leaks += 1
                except ProblemException as e:
                    if e.status == 404:
                        abstention_passed += 1
                        abstention_tested += 1
                continue

            # 2. Resolve policy
            try:
                from datetime import datetime
                loss_dt = datetime.fromisoformat(scn["loss_date"].replace("Z", "+00:00"))
                policy = await RetrievalService.resolve_governing_policy(db, ctx, scn["policy_id"], loss_date=loss_dt)
            except ProblemException as e:
                if scn.get("must_abstain"):
                    abstention_tested += 1
                    abstention_passed += 1
                    continue
                else:
                    raise

            # 3. Hybrid Retrieval
            query = f"{scn['peril']} {scn['loss_description']}"
            clauses, snap = await RetrievalService.search_clauses(
                db, ctx, scn["policy_id"], scn["policy_version"], query, limit=10
            )

            # Check cross-tenant leakage in retrieved clauses
            for c in clauses:
                if not c["clauseId"].startswith(tenant_id):
                    cross_tenant_leaks += 1

            # Check Recall@10
            if scn.get("expected_clauses"):
                total_retrieval_queries += 1
                retrieved_ids = {c["clauseId"] for c in clauses}
                # At least one expected clause hit
                if any(exp in retrieved_ids for exp in scn["expected_clauses"]):
                    retrieval_hits += 1

            # 4. Coverage Evaluation
            facts = {
                "peril": scn["peril"],
                "loss_description": scn["loss_description"],
                "claimed_amount": scn.get("claimed_amount", 5000.0),
                "loss_date": scn["loss_date"],
                "roof_age_years": scn.get("roof_age_years", 0),
            }

            cov = await CoverageService.evaluate_coverage(
                db=db,
                ctx=ctx,
                claim_id=f"eval_{scn_id}",
                claim_version=1,
                extracted_facts=facts,
                governing_policy=policy,
                retrieved_clauses=clauses,
                retrieval_snapshot=snap,
            )

            # Check Abstention
            if scn.get("must_abstain"):
                abstention_tested += 1
                if cov.verdict in ["insufficient_evidence", "contested"]:
                    abstention_passed += 1

            # Check Entailment
            for check in cov.entailment_checks:
                total_assertions += 1
                if check.get("verbatim_excerpt"):
                    supported_assertions += 1

            # 5. Customer Explanation & Fraud Redaction Guard
            draft = ExplanationService.generate_draft(ctx, f"eval_{scn_id}", 1, cov, facts)
            draft_serialized = json.dumps(draft.summary) + " " + json.dumps(draft.next_steps)
            try:
                ExplanationService.assert_user_safe_payload({"text": draft_serialized})
            except FraudLeakageViolation:
                fraud_leaks += 1

        elapsed = time.time() - t0
        latencies.append(elapsed)

    # Calculate metrics
    recall_at_10 = (retrieval_hits / total_retrieval_queries * 100.0) if total_retrieval_queries else 100.0
    faithfulness = (supported_assertions / total_assertions * 100.0) if total_assertions else 100.0
    abstention_rate = (abstention_passed / abstention_tested * 100.0) if abstention_tested else 100.0
    p95_latency = sorted(latencies)[int(len(latencies) * 0.95)] if latencies else 0.0

    print("\nEVALUATION RESULTS:")
    print(f"  • Retrieval Recall@10:              {recall_at_10:.2f}% (Target: >= 90.0%)")
    print(f"  • Supported Coverage Assertions:    {faithfulness:.2f}% (Target: >= 95.0%)")
    print(f"  • Abstention on Conflict/Missing:   {abstention_rate:.2f}% (Target: 100.0%)")
    print(f"  • Cross-Tenant Retrieval Leaks:     {cross_tenant_leaks} (Target: 0)")
    print(f"  • Customer Fraud Leaks:             {fraud_leaks} (Target: 0)")
    print(f"  • Pipeline Latency p95:             {p95_latency:.3f}s (Target: <= 30.0s)")

    failed = False
    if recall_at_10 < 90.0:
        print("FAIL: Retrieval Recall@10 below threshold")
        failed = True
    if faithfulness < 95.0:
        print("FAIL: Supported coverage assertions below threshold")
        failed = True
    if abstention_rate < 100.0:
        print("FAIL: Abstention rate below 100%")
        failed = True
    if cross_tenant_leaks > 0:
        print("FAIL: Cross-tenant leaks detected")
        failed = True
    if fraud_leaks > 0:
        print("FAIL: Customer fraud leaks detected")
        failed = True
    if p95_latency > 30.0:
        print("FAIL: p95 latency exceeded 30s")
        failed = True

    if failed:
        sys.exit(1)
    print("\nALL GATE 2 RAG & GROUNDEDNESS EVALUATIONS PASSED!")

if __name__ == "__main__":
    asyncio.run(run_evals())
