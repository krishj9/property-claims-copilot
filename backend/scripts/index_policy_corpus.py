"""Ingest and embed policy documents for all carriers into the configured database.

Usage (local Ollama embeddings):
    cd backend
    LLM_PROVIDER=ollama LLM_BASE_URL=http://localhost:11434 EMBEDDING_MODEL=qllama/bge-small-en-v1.5 \\
        uv run python scripts/index_policy_corpus.py
"""
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.db.session import AsyncSessionLocal, init_db
from app.services.corpus_service import CorpusService
from app.services.model_provider import get_model_provider
from app.services.policy_service import PolicyService


async def main() -> None:
    settings = get_settings()
    provider = get_model_provider(force_reload=True)
    print(
        f"Indexing policy corpus into {settings.database_url}\n"
        f"  provider={provider.mode}, base_url={provider.base_url}, "
        f"embedding_model={provider.embedding_model}"
    )

    await init_db()

    repo_root = Path(__file__).resolve().parents[2]
    carriers_dir = repo_root / "fixtures" / "carriers"
    policies_dir = repo_root / "fixtures" / "policies"

    t0 = time.time()
    async with AsyncSessionLocal() as db:
        await PolicyService.seed_from_fixture(db, str(carriers_dir / "carrier_a.json"))
        await PolicyService.seed_from_fixture(db, str(carriers_dir / "carrier_b.json"))

        res_a = await CorpusService.ingest_carrier_corpus(
            db, "carrier_a", str(policies_dir / "carrier_a"), "2024.1"
        )
        res_b = await CorpusService.ingest_carrier_corpus(
            db, "carrier_b", str(policies_dir / "carrier_b"), "2024.2"
        )

    elapsed = time.time() - t0
    print(f"carrier_a (2024.1): {res_a}")
    print(f"carrier_b (2024.2): {res_b}")
    print(f"Done in {elapsed:.2f}s.")


if __name__ == "__main__":
    asyncio.run(main())
