import logging
from typing import Any

from socketio.exceptions import ConnectionRefusedError

from app.database import async_session_factory
from app.models import User
from app.realtime import sio
from app.security import get_user_from_token
from app.services import (
    get_room_with_members,
    is_room_member,
    resolve_room_name,
    save_and_broadcast_message,
)

logger = logging.getLogger(__name__)


def _extract_token(environ: dict, auth: Any) -> str | None:
    auth_token = auth.get("token") if isinstance(auth, dict) else None
    if isinstance(auth_token, str):
        return auth_token

    header = environ.get("HTTP_AUTHORIZATION", "")
    parts = header.split()
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1]
    return None


def _is_positive_int(value: object) -> bool:
    return type(value) is int and value > 0


@sio.event
async def connect(sid: str, environ: dict, auth: Any = None) -> None:
    token = _extract_token(environ, auth)
    async with async_session_factory() as db:
        user = await get_user_from_token(db, token)

    if user is None:
        logger.warning("Rejected unauthenticated Socket.IO connection: sid=%s", sid)
        raise ConnectionRefusedError("Authentication required.")

    await sio.save_session(sid, {"user_id": user.id, "user_name": user.name})
    await sio.enter_room(sid, f"user_{user.id}")
    logger.info("Socket.IO connected: user_id=%s sid=%s", user.id, sid)
    await sio.emit(
        "server_response",
        {"message": "You are connected!", "user_id": user.id},
        to=sid,
    )


@sio.event
async def disconnect(sid: str) -> None:
    session = await sio.get_session(sid)
    user_id = session.get("user_id") if isinstance(session, dict) else None
    if user_id is not None:
        logger.info("Socket.IO disconnected: user_id=%s sid=%s", user_id, sid)


@sio.on("join_room")
async def handle_join_room(sid: str, data: Any) -> None:
    session = await sio.get_session(sid)
    user_id = session.get("user_id") if isinstance(session, dict) else None
    if user_id is None:
        await sio.emit("error", {"message": "You must be authenticated."}, to=sid)
        return

    if not isinstance(data, dict) or not _is_positive_int(data.get("room_id")):
        await sio.emit("error", {"message": "Invalid room ID."}, to=sid)
        return

    room_id: int = data["room_id"]
    async with async_session_factory() as db:
        if not await is_room_member(db, user_id, room_id):
            await sio.emit("error", {"message": "You are not a member of this room."}, to=sid)
            return
        room = await get_room_with_members(db, room_id)

    if room is None:
        await sio.emit("error", {"message": "Room not found."}, to=sid)
        return

    await sio.enter_room(sid, f"chat_{room_id}")
    await sio.emit(
        "room_joined",
        {
            "room_id": room_id,
            "room_name": resolve_room_name(room, user_id),
            "message": "Successfully joined the room.",
        },
        to=sid,
    )


@sio.on("leave_room")
async def handle_leave_room(sid: str, data: Any) -> None:
    if not isinstance(data, dict) or not _is_positive_int(data.get("room_id")):
        return
    room_id: int = data["room_id"]
    await sio.leave_room(sid, f"chat_{room_id}")
    await sio.emit("room_left", {"room_id": room_id}, to=sid)


@sio.on("send_message")
async def handle_send_message(sid: str, data: Any) -> None:
    session = await sio.get_session(sid)
    user_id = session.get("user_id") if isinstance(session, dict) else None
    if user_id is None:
        await sio.emit("error", {"message": "Authentication required."}, to=sid)
        return

    if not isinstance(data, dict):
        await sio.emit("error", {"message": "Message must be a JSON object."}, to=sid)
        return

    room_id = data.get("room_id")
    raw_message = data.get("message")

    if not _is_positive_int(room_id):
        await sio.emit("error", {"message": "Invalid room ID."}, to=sid)
        return
    if not isinstance(raw_message, str) or not raw_message.strip():
        await sio.emit("error", {"message": "Message must not be empty."}, to=sid)
        return

    content = raw_message.strip()
    if len(content) > 500:
        await sio.emit("error", {"message": "Message is too long."}, to=sid)
        return

    async with async_session_factory() as db:
        user = await db.get(User, user_id)
        if user is None:
            await sio.emit("error", {"message": "Authentication required."}, to=sid)
            return
        _, error, _ = await save_and_broadcast_message(db, user, room_id, content)

    if error is not None:
        await sio.emit("error", {"message": error}, to=sid)


@sio.on("typing")
async def handle_typing(sid: str, data: Any) -> None:
    session = await sio.get_session(sid)
    if not isinstance(session, dict) or "user_id" not in session:
        return
    if not isinstance(data, dict) or not _is_positive_int(data.get("room_id")):
        return

    user_id: int = session["user_id"]
    room_id: int = data["room_id"]
    is_typing = data.get("is_typing", True)
    if not isinstance(is_typing, bool):
        return

    async with async_session_factory() as db:
        if not await is_room_member(db, user_id, room_id):
            return

    await sio.emit(
        "user_typing",
        {
            "room_id": room_id,
            "user_id": user_id,
            "user_name": session.get("user_name", ""),
            "is_typing": is_typing,
        },
        room=f"chat_{room_id}",
        skip_sid=sid,
    )
