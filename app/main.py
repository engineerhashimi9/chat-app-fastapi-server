from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import socketio
from starlette.exceptions import HTTPException as StarletteHTTPException
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.config import get_settings
from app.database import async_session_factory, engine, init_db
from app.realtime import sio
from app.routers import auth, contacts, rooms
import app.sockets  # noqa: F401 - registers Socket.IO event handlers

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("chat-app-server")
settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        if settings.auto_create_tables:
            await init_db()
            logger.info("Database tables ready.")
        yield
    finally:
        await engine.dispose()
        logger.info("Database connection pool closed.")


fastapi_app = FastAPI(
    title="Chat App Server",
    version="2.0.0",
    lifespan=lifespan,
)

fastapi_app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=settings.cors_origins_list != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@fastapi_app.exception_handler(StarletteHTTPException)
async def http_exception_handler(
    _request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    message = exc.detail if isinstance(exc.detail, str) else "Request failed."
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": message},
        headers=exc.headers,
    )


@fastapi_app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    first = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(part) for part in first.get("loc", []) if part != "body")
    msg = first.get("msg", "Invalid request payload.")
    error_text = f"{field}: {msg}" if field else msg
    return JSONResponse(status_code=400, content={"error": error_text})


@fastapi_app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled exception: %s", exc)
    return JSONResponse(status_code=500, content={"error": "Internal server error."})


@fastapi_app.get("/", tags=["Health"])
async def health_check() -> dict:
    return {"status": "ok", "service": "chat-app-server"}


@fastapi_app.get("/health/db", tags=["Health"])
async def db_health_check() -> JSONResponse:
    try:
        async with async_session_factory() as db:
            await db.execute(select(1))
    except SQLAlchemyError:
        logger.exception("Database health check failed.")
        return JSONResponse(
            status_code=503,
            content={"status": "error", "database": "unreachable"},
        )
    return JSONResponse(status_code=200, content={"status": "ok", "database": "connected"})


fastapi_app.include_router(auth.router)
fastapi_app.include_router(rooms.router)
fastapi_app.include_router(contacts.router)

# Combined ASGI entrypoint serving FastAPI + Socket.IO on the same host/port
app = socketio.ASGIApp(sio, other_asgi_app=fastapi_app)
