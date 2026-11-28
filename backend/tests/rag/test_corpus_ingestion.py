import pytest
from pathlib import Path
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import PolicyDocument, PolicyClause
from app.services.corpus_service import CorpusService
from app.services.model_provider import get_model_provider

@pytest.mark.asyncio
async def test_corpus_ingestion_carrier_a_and_b(session_factory):
    base_dir = Path(__file__).resolve().parents[3]
    corpus_a = base_dir / "fixtures" / "policies" / "carrier_a"
    corpus_b = base_dir / "fixtures" / "policies" / "carrier_b"

    async with session_factory() as db:
        # Ingest Carrier A
        res_a = await CorpusService.ingest_carrier_corpus(
            db=db,
            tenant_id="carrier_a",
            corpus_dir=str(corpus_a),
            corpus_version="2024.1",
        )
        assert res_a["documents_ingested"] == 3
        assert res_a["clauses_ingested"] >= 10

        # Ingest Carrier B
        res_b = await CorpusService.ingest_carrier_corpus(
            db=db,
            tenant_id="carrier_b",
            corpus_dir=str(corpus_b),
            corpus_version="2024.2",
        )
        assert res_b["documents_ingested"] == 3
        assert res_b["clauses_ingested"] >= 8

        # Verify Carrier A clauses
        clauses_a = await CorpusService.get_policy_clauses(
            db=db, tenant_id="carrier_a", policy_id="POL-A-HO3-001", policy_version="2024.1"
        )
        assert len(clauses_a) >= 10
        clause_ids_a = {c.clause_id for c in clauses_a}
        assert "carrier_a:2024.1:END-WB-01:1" in clause_ids_a
        assert "carrier_a:2024.1:SEC-I-EXCL-WATER:6" in clause_ids_a

        # Verify endorsement override mapping
        wb_clause = next(c for c in clauses_a if c.clause_id == "carrier_a:2024.1:END-WB-01:1")
        assert "carrier_a:2024.1:SEC-I-EXCL-WATER:6" in wb_clause.overrides_clause_ids
        assert wb_clause.doc_type == "endorsement"

        # Verify embeddings were generated and have 384 dimensions
        assert wb_clause.embedding is not None
        assert len(wb_clause.embedding) == 384

        # Verify Carrier B clauses
        clauses_b = await CorpusService.get_policy_clauses(
            db=db, tenant_id="carrier_b", policy_id="POL-B-HO3-002", policy_version="2024.2"
        )
        clause_ids_b = {c.clause_id for c in clauses_b}
        assert "carrier_b:2024.2:END-ROOF-ACV-02:1" in clause_ids_b

        # Verify tenant isolation in database queries
        # Carrier A must NOT see Carrier B clauses
        res_cross = await db.execute(
            select(PolicyClause).where(
                PolicyClause.tenant_id == "carrier_a",
                PolicyClause.policy_id == "POL-B-HO3-002",
            )
        )
        assert len(list(res_cross.scalars().all())) == 0

        # Verify documents precedence ordering
        docs_a = await CorpusService.get_policy_documents(
            db=db, tenant_id="carrier_a", policy_id="POL-A-HO3-001", policy_version="2024.1"
        )
        assert len(docs_a) == 3
        assert docs_a[0].doc_type == "endorsement"
        assert docs_a[0].precedence_rank == 100
        assert docs_a[1].doc_type == "declarations"
        assert docs_a[1].precedence_rank == 50
        assert docs_a[2].doc_type == "base"
        assert docs_a[2].precedence_rank == 10

@pytest.mark.asyncio
async def test_reingestion_is_idempotent(session_factory):
    base_dir = Path(__file__).resolve().parents[3]
    corpus_a = base_dir / "fixtures" / "policies" / "carrier_a"

    async with session_factory() as db:
        res1 = await CorpusService.ingest_carrier_corpus(
            db=db, tenant_id="carrier_a", corpus_dir=str(corpus_a), corpus_version="2024.1"
        )
        res2 = await CorpusService.ingest_carrier_corpus(
            db=db, tenant_id="carrier_a", corpus_dir=str(corpus_a), corpus_version="2024.1"
        )
        assert res1["documents_ingested"] == res2["documents_ingested"]
        assert res1["clauses_ingested"] == res2["clauses_ingested"]

        clauses = await CorpusService.get_policy_clauses(
            db=db, tenant_id="carrier_a", policy_id="POL-A-HO3-001", policy_version="2024.1"
        )
        assert len(clauses) == res1["clauses_ingested"]
