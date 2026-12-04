import logging
import time
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.routers.analysis import router as analysis_router
from app.routers.health import router as health_router
from app.routers.priority import router as priority_router

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(settings.service_name)

app = FastAPI(
    title="CivicConnect ML Service",
    version=settings.api_version,
    description="Dedicated FastAPI microservice for CivicConnect AI/ML capabilities.",
)

# Configure CORS only if origins are explicitly provided (prefer Express backend proxy)
if settings.cors_origin_list:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start_time = time.perf_counter()
    response = await call_next(request)
    duration_ms = (time.perf_counter() - start_time) * 1000
    logger.info(
        "%s %s -> %d (%.2f ms)",
        request.method,
        request.url.path,
        response.status_code,
        duration_ms,
    )
    return response


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=500,
        content={
            "success": False,
            "error": "Internal server error",
        },
    )


app.include_router(health_router)
app.include_router(analysis_router)
app.include_router(priority_router)


@app.on_event("startup")
async def preload_model() -> None:
    """Preload TinyCLIP ONNX session once at startup so /health reflects readiness."""
    from app.services.clip_service import get_clip_analyzer

    try:
        get_clip_analyzer()
        logger.info("TinyCLIP ONNX model preloaded successfully.")
    except Exception as exc:
        logger.exception("Failed to preload TinyCLIP ONNX model at startup: %s", exc)
