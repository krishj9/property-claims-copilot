import json
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import PolicyDocument, PolicyClause
from app.services.model_provider import get_model_provider

class CorpusService:
    @staticmethod
    def compute_sha256(content: str) -> str:
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    @staticmethod
    async def ingest_carrier_corpus(
        db: AsyncSession,
        tenant_id: str,
        corpus_dir: str,
        corpus_version: str = "2024.1",
    ) -> Dict[str, Any]:
        """Ingest all JSON policy documents for a carrier, chunk into clauses with stable IDs,
        generate deterministic embeddings, and persist to database."""
        path = Path(corpus_dir)
        if not path.exists():
            return {"documents_ingested": 0, "clauses_ingested": 0}

        model_provider = get_model_provider()
        docs_ingested = 0
        clauses_ingested = 0

        # Scan for .json document files
        doc_files = sorted(list(path.glob("*.json")))
        for doc_file in doc_files:
            content_str = doc_file.read_text(encoding="utf-8")
            data = json.loads(content_str)
            doc_id = data["doc_id"]
            doc_type = data.get("doc_type", "base")
            precedence_rank = data.get("precedence_rank", 10)
            policy_id = data["policy_id"]
            policy_version = data.get("policy_version", corpus_version)
            eff_from = datetime.fromisoformat(data["effective_from"].replace("Z", "+00:00"))
            eff_to = datetime.fromisoformat(data["effective_to"].replace("Z", "+00:00"))
            doc_sha256 = CorpusService.compute_sha256(content_str)

            # Check existing document
            existing_doc = (
                await db.execute(
                    select(PolicyDocument).where(
                        PolicyDocument.tenant_id == tenant_id,
                        PolicyDocument.doc_id == doc_id,
                        PolicyDocument.corpus_version == corpus_version,
                    )
                )
            ).scalars().first()

            if existing_doc:
                existing_doc.sha256 = doc_sha256
                existing_doc.precedence_rank = precedence_rank
                existing_doc.effective_from = eff_from
                existing_doc.effective_to = eff_to
            else:
                new_doc = PolicyDocument(
                    doc_id=doc_id,
                    tenant_id=tenant_id,
                    policy_id=policy_id,
                    policy_version=policy_version,
                    doc_type=doc_type,
                    precedence_rank=precedence_rank,
                    effective_from=eff_from,
                    effective_to=eff_to,
                    sha256=doc_sha256,
                    corpus_version=corpus_version,
                )
                db.add(new_doc)
            docs_ingested += 1

            # Remove old clauses for this doc and re-insert
            await db.execute(
                delete(PolicyClause).where(
                    PolicyClause.tenant_id == tenant_id,
                    PolicyClause.doc_id == doc_id,
                    PolicyClause.corpus_version == corpus_version,
                )
            )

            for clause_data in data.get("clauses", []):
                section = clause_data["section"]
                page = clause_data.get("page", 1)
                heading = clause_data["heading"]
                text = clause_data["text"]
                overrides = clause_data.get("overrides_clause_ids", [])

                # Stable Clause ID format: {tenant_id}:{policy_version}:{section}:{page}
                clause_id = f"{tenant_id}:{policy_version}:{section}:{page}"
                quoted_span_hash = CorpusService.compute_sha256(text.strip())
                embedding = model_provider.get_embedding(f"{heading} {text}")

                clause = PolicyClause(
                    clause_id=clause_id,
                    tenant_id=tenant_id,
                    policy_id=policy_id,
                    policy_version=policy_version,
                    doc_id=doc_id,
                    doc_type=doc_type,
                    section=section,
                    page=page,
                    heading=heading,
                    text=text,
                    quoted_span_hash=quoted_span_hash,
                    overrides_clause_ids=overrides,
                    embedding=embedding,
                    corpus_version=corpus_version,
                )
                db.add(clause)
                clauses_ingested += 1

        await db.commit()
        return {
            "tenant_id": tenant_id,
            "documents_ingested": docs_ingested,
            "clauses_ingested": clauses_ingested,
        }

    @staticmethod
    async def get_policy_clauses(
        db: AsyncSession,
        tenant_id: str,
        policy_id: str,
        policy_version: str,
    ) -> List[PolicyClause]:
        """Fetch all policy clauses for a given tenant, policy, and version."""
        res = await db.execute(
            select(PolicyClause).where(
                PolicyClause.tenant_id == tenant_id,
                PolicyClause.policy_id == policy_id,
                PolicyClause.policy_version == policy_version,
            ).order_by(PolicyClause.page.asc(), PolicyClause.clause_id.asc())
        )
        return list(res.scalars().all())

    @staticmethod
    async def get_policy_documents(
        db: AsyncSession,
        tenant_id: str,
        policy_id: str,
        policy_version: str,
    ) -> List[PolicyDocument]:
        """Fetch all policy documents for a given tenant, policy, and version sorted by precedence."""
        res = await db.execute(
            select(PolicyDocument).where(
                PolicyDocument.tenant_id == tenant_id,
                PolicyDocument.policy_id == policy_id,
                PolicyDocument.policy_version == policy_version,
            ).order_by(PolicyDocument.precedence_rank.desc())
        )
        return list(res.scalars().all())
