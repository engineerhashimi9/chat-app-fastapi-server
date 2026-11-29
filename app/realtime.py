import socketio

from app.config import get_settings

settings = get_settings()

client_manager = (
    socketio.AsyncRedisManager(settings.redis_url)
    if settings.redis_url
    else None
)

sio = socketio.AsyncServer(
    async_mode="asgi",
    cors_allowed_origins=settings.socketio_cors_origins,
    client_manager=client_manager,
    ping_interval=25,
    ping_timeout=60,
)