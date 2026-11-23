import pytest
import asyncio
from typing import AsyncGenerator
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

from app.main import app
from app.db.models import Base
from app.db.session import get_db
from app.auth import create_dev_token
from app.services.policy_service import PolicyService

from pathlib import Path
import os

from sqlalchemy.pool import NullPool

# Default: file-backed SQLite. Set TEST_DATABASE_URL=postgresql+asyncpg://... to run the
# identical suite (incl. the concurrency tests) against Postgres.
TEST_DB_FILE = Path(__file__).parent / "test_suite.db"
TEST_DB_URL = os.environ.get("TEST_DATABASE_URL", f"sqlite+aiosqlite:///{TEST_DB_FILE}")
IS_POSTGRES = TEST_DB_URL.startswith("postgresql")

test_engine = create_async_engine(
    TEST_DB_URL,
    echo=False,
    # Each test has its own event loop; pooled asyncpg connections cannot cross loops.
    poolclass=NullPool if IS_POSTGRES else None,
) if IS_POSTGRES else create_async_engine(TEST_DB_URL, echo=False)
TestSessionLocal = async_sessionmaker(
    bind=test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)

async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
    async with TestSessionLocal() as session:
        yield session

app.dependency_overrides[get_db] = override_get_db

@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()

@pytest.fixture(autouse=True)
async def setup_test_db():
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    # Seed Carrier A and Carrier B
    import json
    from pathlib import Path
    base_dir = Path(__file__).resolve().parent.parent.parent
    ca_path = base_dir / "fixtures" / "carriers" / "carrier_a.json"
    cb_path = base_dir / "fixtures" / "carriers" / "carrier_b.json"

    async with TestSessionLocal() as session:
        await PolicyService.seed_from_fixture(session, str(ca_path))
        await PolicyService.seed_from_fixture(session, str(cb_path))

    yield

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

@pytest.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as c:
        yield c

@pytest.fixture
def auth_headers_carrier_a_claimant():
    token = create_dev_token(
        tenant_id="carrier_a",
        actor_id="usr_a1_claimant",
        role="claimant",
        email="alice.adams@example.com",
    )
    return {"Authorization": f"Bearer {token}"}

@pytest.fixture
def auth_headers_carrier_a_adjuster():
    token = create_dev_token(
        tenant_id="carrier_a",
        actor_id="adj_a_staff",
        role="adjuster",
        email="aaron.adjuster@apexmutual.example.com",
    )
    return {"Authorization": f"Bearer {token}"}

@pytest.fixture
def auth_headers_carrier_b_claimant():
    token = create_dev_token(
        tenant_id="carrier_b",
        actor_id="usr_b1_claimant",
        role="claimant",
        email="bob.brown@example.com",
    )
    return {"Authorization": f"Bearer {token}"}

@pytest.fixture
def auth_headers_carrier_b_adjuster():
    token = create_dev_token(
        tenant_id="carrier_b",
        actor_id="adj_b_staff",
        role="adjuster",
        email="betty.adjuster@beaconshield.example.com",
    )
    return {"Authorization": f"Bearer {token}"}

@pytest.fixture
def auth_headers_carrier_a_claimant2():
    """Second claimant in the SAME tenant (ownership tests)."""
    token = create_dev_token(
        tenant_id="carrier_a",
        actor_id="usr_a2_claimant",
        role="claimant",
        email="alan.archer@example.com",
    )
    return {"Authorization": f"Bearer {token}"}

@pytest.fixture
def session_factory():
    """Direct DB access for assertions / state manipulation (same DB as the app)."""
    return TestSessionLocal
