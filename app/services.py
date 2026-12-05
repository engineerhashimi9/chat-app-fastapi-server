import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Message, Room, User, UserRoom, utcnow
from app.realtime import sio

logger = logging.getLogger(__name__)


def direct_room_key(user_a_id: int, user_b_id: int) -> str:
    low, high = sorted((user_a_id, user_b_id))
    return f"dm:{low}:{high}"


def resolve_room_name(room: Room, current_user_id: int) -> str:
    if not room.is_group:
        for membership in room.user_memberships:
            if membership.user_id != current_user_id and membership.user is not None:
                return membership.user.name
    return room.name


def serialize_room(room: Room, current_user_id: int) -> dict:
    return {
        "id": room.id,
        "name": resolve_room_name(room, current_user_id),
        "is_group": room.is_group,
        "last_message": room.last_message or "",
        "last_message_at": (
            room.last_message_at.isoformat() if room.last_message_at is not None else None
        ),
    }


def serialize_message(message: Message, author: User | None = None) -> dict:
    msg_author = author or message.author
    return {
        "id": message.id,
        "room_id": message.room_id,
        "author": msg_author.name,
        "author_id": message.author_id,
        "message": message.message,
        "created_at": (
            message.created_at.isoformat() if message.created_at is not None else None
        ),
    }


async def is_room_member(db: AsyncSession, user_id: int, room_id: int) -> bool:
    stmt = select(UserRoom.id).where(
        UserRoom.user_id == user_id,
        UserRoom.room_id == room_id,
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none() is not None


async def get_room_with_members(db: AsyncSession, room_id: int) -> Room | None:
    stmt = (
        select(Room)
        .where(Room.id == room_id)
        .options(selectinload(Room.user_memberships).selectinload(UserRoom.user))
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def get_or_create_direct_room(
    db: AsyncSession,
    user: User,
    receiver: User,
    custom_name: str | None = None,
) -> tuple[Room, bool]:
    key = direct_room_key(user.id, receiver.id)

    async def _fetch_by_key() -> Room | None:
        stmt = (
            select(Room)
            .where(Room.direct_key == key)
            .options(selectinload(Room.user_memberships).selectinload(UserRoom.user))
        )
        result = await db.execute(stmt)
        return result.scalar_one_or_none()

    existing = await _fetch_by_key()
    if existing is not None:
        return existing, False

    room = Room(
        name=custom_name or f"{user.name}-{receiver.name}",
        is_group=False,
        direct_key=key,
    )
    room.user_memberships.extend(
        [UserRoom(user_id=user.id), UserRoom(user_id=receiver.id)]
    )
    db.add(room)

    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = await _fetch_by_key()
        if existing is not None:
            return existing, False
        raise

    created = await _fetch_by_key()
    return created or room, True


async def save_and_broadcast_message(
    db: AsyncSession,
    user: User,
    room_id: int,
    content: str,
) -> tuple[dict | None, str | None, int]:
    if not await is_room_member(db, user.id, room_id):
        return None, "You are not a member of this room.", 403

    room = await db.get(Room, room_id)
    if room is None:
        return None, "Room not found.", 404

    now = utcnow()
    message = Message(
        author_id=user.id,
        room_id=room_id,
        message=content,
        created_at=now,
    )
    room.last_message = content
    room.last_message_at = now
    db.add(message)

    try:
        await db.commit()
        await db.refresh(message)
    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Could not save message.")
        return None, "Could not save message.", 500

    payload = serialize_message(message, author=user)
    try:
        await sio.emit("new_message", payload, room=f"chat_{room_id}")
    except Exception:
        logger.exception(
            "Message saved but realtime broadcast failed: room_id=%s message_id=%s",
            room_id,
            message.id,
        )
    return payload, None, 201
