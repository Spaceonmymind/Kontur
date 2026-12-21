import asyncio
import logging
import math
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis import Redis
from sqlalchemy import create_engine, text
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.cors import CORSMiddleware

from .config import Settings, load_settings
from .logging import configure_logging
from .storage import Storage

logger = logging.getLogger("kontur")


def problem(status: int, title: str, request_id: str, *, insufficient=False) -> JSONResponse:
    return JSONResponse(
        {"type": "about:blank", "title": title, "status": status, "request_id": request_id,
         **({"state":"INSUFFICIENT_DATA"} if insufficient else {})},
        status_code=status,
        media_type="application/problem+json",
        headers={"X-Request-ID": request_id, "X-Content-Type-Options": "nosniff",
                 "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                 "Cache-Control": "no-store"},
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    from .finance_adapter import check_runtime
    check_runtime(settings)
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.engine = create_engine(
            settings.database_url.get_secret_value(),
            pool_pre_ping=True, hide_parameters=True,
            pool_timeout=settings.dependency_timeout_seconds,
            connect_args={"connect_timeout": math.ceil(settings.dependency_timeout_seconds)},
        )
        app.state.redis = Redis.from_url(
            settings.redis_url.get_secret_value(),
            socket_connect_timeout=settings.dependency_timeout_seconds,
            socket_timeout=settings.dependency_timeout_seconds,
        )
        app.state.storage = Storage(settings.storage_root)
        from .calculation_service import enabled, pump
        task = asyncio.create_task(pump(app)) if enabled(settings) else None
        from .document_jobs import processing_enabled, pump as document_pump
        doc_task = asyncio.create_task(document_pump(app)) if processing_enabled(settings) else None
        from .research_jobs import pump as research_pump
        web_task = asyncio.create_task(research_pump(app)) if settings.web_research_available() else None
        from .workflow_jobs import pump as workflow_pump
        workflow_task = asyncio.create_task(workflow_pump(app)) if settings.workflow_enabled else None
        from .export_jobs import pump as export_pump
        export_task = asyncio.create_task(export_pump(app)) if enabled(settings) else None
        yield
        if export_task:
            export_task.cancel()
            await asyncio.gather(export_task, return_exceptions=True)
        if workflow_task:
            workflow_task.cancel()
            await asyncio.gather(workflow_task, return_exceptions=True)
        if web_task:
            web_task.cancel()
            await asyncio.gather(web_task, return_exceptions=True)
        if doc_task:
            doc_task.cancel()
            await asyncio.gather(doc_task, return_exceptions=True)
        if task:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
        app.state.redis.close()
        app.state.engine.dispose()

    app = FastAPI(title="KONTUR", version="1.0.1", lifespan=lifespan)
    app.state.settings = settings
    from .auth import router as auth_router
    app.include_router(auth_router)
    from .projects import router as projects_router
    app.include_router(projects_router)
    from .calculations import router as calculations_router
    app.include_router(calculations_router)
    from .exports import router as export_router
    app.include_router(export_router)
    from .documents import router as documents_router
    app.include_router(documents_router)
    from .ai_admin import router as ai_router
    app.include_router(ai_router)
    from .platform_admin import router as platform_admin_router
    app.include_router(platform_admin_router)
    from .ai_context import router as ai_context_router
    app.include_router(ai_context_router)
    from .research_api import router as research_router
    app.include_router(research_router)
    from .workflow_api import router as workflow_router
    app.include_router(workflow_router)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET"],
        allow_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id
        host = request.headers.get("host", "").split(":", 1)[0].lower()
        if host not in settings.allowed_hosts:
            return problem(400, "Invalid host", request_id)
        origin = request.headers.get("origin")
        if settings.environment == "production" and origin and origin not in settings.cors_origins:
            return problem(403, "Invalid origin", request_id)
        if request.headers.get("transfer-encoding"):
            return problem(411, "Content length required", request_id)
        size = request.headers.get("content-length")
        if size:
            try:
                if int(size) < 0 or int(size) > settings.max_request_bytes:
                    return problem(413, "Request too large", request_id)
            except ValueError:
                return problem(400, "Invalid request", request_id)
        try:
            response = await call_next(request)
        except Exception as exc:
            logger.error("failure", extra={"event": "request_failed", "request_id": request_id,
                                           "error_type": type(exc).__name__})
            response = problem(500, "Internal server error", request_id)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        logger.info("request", extra={"event": "request_completed", "request_id": request_id})
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return problem(422, "Invalid request", request.state.request_id)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        from .analysis_interaction import InputProblem
        if isinstance(exc,InputProblem):
            return problem(exc.status_code,exc.detail,request.state.request_id)
        if (exc.status_code == 422 and isinstance(exc.detail, dict)
                and exc.detail.get("state") == "INSUFFICIENT_DATA"):
            return problem(422, "Insufficient financial inputs", request.state.request_id,
                           insufficient=True)
        return problem(exc.status_code, "Request failed", request.state.request_id)

    @app.get("/health/live")
    def live():
        return {"status": "alive"}

    def check_dependencies() -> None:
        with app.state.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        app.state.redis.ping()
        if not app.state.storage.ready():
            raise RuntimeError("storage unavailable")

    @app.get("/health/ready")
    async def ready(request: Request):
        try:
            await asyncio.wait_for(asyncio.to_thread(check_dependencies),
                                   timeout=settings.dependency_timeout_seconds * 3)
        except Exception as exc:
            logger.warning("dependency", extra={"event": "readiness_failed",
                                               "request_id": request.state.request_id,
                                               "error_type": type(exc).__name__})
            return problem(503, "Service unavailable", request.state.request_id)
        return {"status": "ready"}

    @app.get("/api/v1/info")
    def info(details: bool = False):
        return {"service": "kontur", "version": "0.1.0", "api": "v1", "details": details}

    return app
