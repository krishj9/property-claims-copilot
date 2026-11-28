import re
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional, Tuple
from rank_bm25 import BM25Okapi
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import TenantContext, ProblemException
from app.db.models import Policy, PolicyClause, PolicyDocument
from app.services.model_provider import get_model_provider

def _tokenize(text: str) -> List[str]:
    return re.findall(r"[a-z0-9]+", text.lower())

class RetrievalService:
    @staticmethod
    async def resolve_governing_policy(
        db: AsyncSession,
        ctx: TenantContext,
        policy_id: str,
        loss_date: Optional[datetime] = None,
    ) -> Policy:
        """Resolve policy strictly bound to ctx.tenant_id, and optionally check effective window."""
        res = await db.execute(
            select(Policy).where(
                Policy.tenant_id == ctx.tenant_id,
                Policy.policy_id == policy_id,
            )
        )
        policy = res.scalars().first()
        if not policy:
            raise ProblemException(
                status=404,
                code="POLICY_NOT_FOUND",
                title="Policy Not Found",
                detail=f"Policy {policy_id} not found for tenant {ctx.tenant_id}",
            )

        if loss_date is not None:
            eff_from = policy.effective_from
            if eff_from.tzinfo is None:
                eff_from = eff_from.replace(tzinfo=timezone.utc)
            eff_to = policy.effective_to
            if eff_to.tzinfo is None:
                eff_to = eff_to.replace(tzinfo=timezone.utc)
            if loss_date.tzinfo is None:
                loss_date = loss_date.replace(tzinfo=timezone.utc)
            if not (eff_from <= loss_date <= eff_to):
                raise ProblemException(
                    status=422,
                    code="POLICY_OUT_OF_EFFECTIVE_WINDOW",
                    title="Policy Out of Effective Window",
                    detail=f"Loss date {loss_date.date()} is outside policy term ({eff_from.date()} to {eff_to.date()})",
                )

        return policy

    @staticmethod
    async def search_clauses(
        db: AsyncSession,
        ctx: TenantContext,
        policy_id: str,
        policy_version: str,
        query: str,
        limit: int = 10,
        similarity_floor: float = 0.15,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """Hybrid BM25 + dense vector clause search scoped to tenant and policy.
        Returns:
            (clauses, retrieval_snapshot)
        where clauses match specs/mcp-tools.json search_policy_clauses schema,
        and retrieval_snapshot captures query and scores for audit."""
        # 1. Fetch all candidate clauses strictly for this tenant + policy + version
        query_clauses = select(PolicyClause).where(
            PolicyClause.tenant_id == ctx.tenant_id,
            PolicyClause.policy_id == policy_id,
            PolicyClause.policy_version == policy_version,
        )
        res = await db.execute(query_clauses)
        clauses = list(res.scalars().all())

        if not clauses or not query.strip():
            snapshot = {
                "query": query,
                "policyId": policy_id,
                "policyVersion": policy_version,
                "similarityFloor": similarity_floor,
                "totalCandidates": 0,
                "topKClauseIds": [],
            }
            return [], snapshot

        # 2. Sparse BM25 Scoring
        tokenized_corpus = [_tokenize(f"{c.heading} {c.text}") for c in clauses]
        bm25 = BM25Okapi(tokenized_corpus)
        query_tokens = _tokenize(query)
        bm25_scores = bm25.get_scores(query_tokens) if query_tokens else [0.0] * len(clauses)

        # 3. Dense Vector Scoring
        model_provider = get_model_provider()
        query_vec = model_provider.get_embedding(query)
        dense_scores = []
        for c in clauses:
            if c.embedding:
                score = model_provider.cosine_similarity(query_vec, c.embedding)
            else:
                score = 0.0
            dense_scores.append(score)

        # 4. Rank items for Reciprocal Rank Fusion (RRF)
        # Sort indices by BM25 descending
        bm25_ranked_indices = sorted(range(len(clauses)), key=lambda i: bm25_scores[i], reverse=True)
        dense_ranked_indices = sorted(range(len(clauses)), key=lambda i: dense_scores[i], reverse=True)

        bm25_ranks = {idx: rank + 1 for rank, idx in enumerate(bm25_ranked_indices)}
        dense_ranks = {idx: rank + 1 for rank, idx in enumerate(dense_ranked_indices)}

        scored_candidates = []
        k_rrf = 60
        for i, c in enumerate(clauses):
            s_bm25 = float(bm25_scores[i])
            s_dense = float(dense_scores[i])

            # Similarity floor check: must meet dense floor OR have positive lexical match
            if s_dense < similarity_floor and s_bm25 <= 0.0:
                continue

            # RRF calculation
            rrf_score = 0.0
            if s_bm25 > 0.0:
                rrf_score += 1.0 / (k_rrf + bm25_ranks[i])
            if s_dense >= similarity_floor:
                rrf_score += 1.0 / (k_rrf + dense_ranks[i])

            scored_candidates.append(
                (
                    rrf_score,
                    s_dense,
                    s_bm25,
                    c,
                )
            )

        # 5. Sort by RRF score descending
        scored_candidates.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
        top_candidates = scored_candidates[:limit]

        # 6. Format projection matching specs/mcp-tools.json search_policy_clauses
        formatted_clauses = []
        top_ids = []
        for rrf_score, dense_score, bm25_score, clause in top_candidates:
            top_ids.append(clause.clause_id)
            formatted_clauses.append(
                {
                    "clauseId": clause.clause_id,
                    "documentVersion": clause.policy_version,
                    "page": clause.page,
                    "text": clause.text,
                    # Extra metadata preserved for internal services
                    "heading": clause.heading,
                    "section": clause.section,
                    "docType": clause.doc_type,
                    "docId": clause.doc_id,
                    "overridesClauseIds": clause.overrides_clause_ids or [],
                    "denseScore": round(dense_score, 4),
                    "sparseScore": round(bm25_score, 4),
                    "rrfScore": round(rrf_score, 6),
                }
            )

        snapshot = {
            "query": query,
            "policyId": policy_id,
            "policyVersion": policy_version,
            "similarityFloor": similarity_floor,
            "totalCandidates": len(clauses),
            "topKClauseIds": top_ids,
            "scores": [
                {
                    "clauseId": c["clauseId"],
                    "dense": c["denseScore"],
                    "sparse": c["sparseScore"],
                    "rrf": c["rrfScore"],
                }
                for c in formatted_clauses
            ],
        }

        return formatted_clauses, snapshot
