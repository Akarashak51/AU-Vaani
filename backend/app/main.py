import datetime as dt
import uuid

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.admin import router as admin_router
from app.api.analytics import router as analytics_router
from app.api.audits import privacy_router
from app.api.audits import router as audits_router
from app.api.kb import router as kb_router
from app.api.sessions import router as sessions_router
from app.api.supervisor import router as supervisor_router
from app.api.voice import router as voice_router
from app.config import get_settings
from app.control_plane.errors import ControlPlaneError
from app.db.session import check_data_mode, check_postgres, check_redis
from app.dialogue.factory import should_use_bedrock

settings = get_settings()
app = FastAPI(
    title="AU Vaani API",
    version="1.1.2",
    description="Zero-Bypass Multilingual Inbound Voice Banking Agent (Simulated Integration)",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_standard_headers(request: Request, call_next) -> Response:
    req_id = request.headers.get("X-Request-Id", str(uuid.uuid4()))
    response = await call_next(request)
    response.headers["X-Request-Id"] = req_id
    response.headers["X-Integration-Mode"] = settings.integration_mode
    return response


@app.exception_handler(ControlPlaneError)
async def control_plane_exception_handler(_request: Request, exc: ControlPlaneError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.http_status,
        content=exc.to_envelope(integration_mode=settings.integration_mode),
    )


app.include_router(sessions_router)
app.include_router(admin_router)
app.include_router(kb_router)
app.include_router(voice_router)
app.include_router(audits_router)
app.include_router(privacy_router)
app.include_router(supervisor_router)
app.include_router(analytics_router)


@app.get("/api/v1/health")
async def health() -> dict:
    return {
        "status": "ok",
        "service": "au-vaani-backend",
        "version": app.version,
        "integration_mode": settings.integration_mode,
        "timestamp": dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z"),
    }


@app.get("/api/v1/ready")
async def ready() -> JSONResponse:
    pg_status = await check_postgres()
    redis_status = await check_redis()
    all_up = pg_status == "up" and redis_status == "up"
    data_mode = await check_data_mode() if pg_status == "up" else "UNKNOWN"
    return JSONResponse(
        status_code=200 if all_up else 503,
        content={
            "status": "ready" if all_up else "degraded",
            "dependencies": {"postgres": pg_status, "redis": redis_status},
            "provider_stack": settings.provider_stack,
            "aws_region": settings.aws_region,
            "inference_residency": settings.inference_residency,
            "nlu_engine": "bedrock_converse" if should_use_bedrock(settings)[0] else "deterministic_fallback",
            "kb_embed_mode": settings.kb_embed_mode,
            "data_mode": data_mode,
            "integration_mode": settings.integration_mode,
            "timestamp": dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z"),
        },
    )
