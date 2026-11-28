import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError

from app.config import get_settings
from app.auth import ProblemException
from app.db.session import init_db, AsyncSessionLocal
from app.services.policy_service import PolicyService

from app.api.dev_auth import router as dev_auth_router
from app.api.v1.policies import router as policies_router
from app.api.v1.sessions import router as sessions_router
from app.api.v1.evidence import router as evidence_router
from app.api.v1.claims import router as claims_router
from app.api.v1.adjuster import router as adjuster_router
from app.api.v1.partner import router as partner_router
from app.api.v1.devices_notifications import router as devices_notifications_router
from app.mcp.server import router as mcp_router
from app.a2a.mock_partner import router as a2a_mock_partner_router

settings = get_settings()

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Refuse to boot with the well-known dev signing secret when mock OIDC is off.
    if not settings.mock_oidc and settings.jwt_secret.startswith("dev-secret"):
        raise RuntimeError("JWT_SECRET must be set to a non-default value when MOCK_OIDC is false")

    # Initialize DB schemas
    await init_db()

    # Seed carrier fixtures if present
    fixtures_dir = Path(settings.fixtures_dir)
    if not fixtures_dir.exists():
        fixtures_dir = Path(__file__).resolve().parent.parent.parent / "fixtures" / "carriers"
    carrier_a_path = fixtures_dir / "carrier_a.json"
    carrier_b_path = fixtures_dir / "carrier_b.json"

    async with AsyncSessionLocal() as session:
        if carrier_a_path.exists():
            await PolicyService.seed_from_fixture(session, str(carrier_a_path))
        if carrier_b_path.exists():
            await PolicyService.seed_from_fixture(session, str(carrier_b_path))

    yield

app = FastAPI(
    title="Claims Copilot API",
    version="2.2.0",
    description="Insurance Claims Copilot Backend Service - Milestone 1",
    lifespan=lifespan,
)

# RFC-7807 Problem Exception Handler
@app.exception_handler(ProblemException)
async def problem_exception_handler(request: Request, exc: ProblemException):
    trace_id = str(uuid.uuid4())
    headers = {"Content-Type": "application/problem+json"}
    if exc.headers:
        headers.update(exc.headers)
    return JSONResponse(
        status_code=exc.status,
        content={
            "type": f"https://api.claims-copilot.example.com/errors/{exc.code.lower()}",
            "title": exc.title,
            "status": exc.status,
            "code": exc.code,
            "detail": exc.detail,
            "traceId": trace_id,
        },
        headers=headers,
    )

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    trace_id = str(uuid.uuid4())
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "type": "https://api.claims-copilot.example.com/errors/validation_error",
            "title": "Validation Error",
            "status": 422,
            "code": "VALIDATION_ERROR",
            "detail": str(exc.errors()),
            "traceId": trace_id,
        },
        headers={"Content-Type": "application/problem+json"},
    )

@app.get("/health", tags=["system"])
async def health_check():
    return {"status": "ok"}

# Mount V1 routers
app.include_router(dev_auth_router)
app.include_router(policies_router, prefix="/v1")
app.include_router(sessions_router, prefix="/v1")
app.include_router(evidence_router, prefix="/v1")
app.include_router(claims_router, prefix="/v1")
app.include_router(adjuster_router, prefix="/v1")
app.include_router(partner_router, prefix="/v1")
app.include_router(devices_notifications_router, prefix="/v1")
app.include_router(mcp_router)
app.include_router(a2a_mock_partner_router)
