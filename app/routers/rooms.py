from fastapi import APIRouter, HTTPException, Path, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import selectinload

from app.models import Message, Room, User, UserRoom
from app.schemas import (
    CreateRoomRequest,
    CreateRoomResponse,
    DirectRoomRequest,
    DirectRoomResponse,
    MessageOut,
    MessagesListResponse,
    RoomOut,
    RoomsListResponse,
    SendMessageRequest,
    SendMessageResponse,
)
from app.security import CurrentUser, DbSession
from app.services import (
    get_or_create_direct_room,
    is_room_member,
    save_and_broadcast_message,
    serialize_message,
    serialize_room,
)

router = APIRouter(prefix="/api", tags=["Rooms & Messages"])


@router.get("/rooms", response_model=RoomsListResponse)
async def get_rooms(current_user: CurrentUser, db: DbSession) -> RoomsListResponse:
    stmt = (
        select(Room)
        .join(UserRoom, UserRoom.room_id == Room.id)
        .where(UserRoom.user_id == current_user.id)
        .options(selectinload(Room.user_memberships).selectinload(UserRoom.user))
        .order_by(func.coalesce(Room.last_message_at, Room.created_at).desc())
    )
    result = await db.execute(stmt)
    rooms = result.scalars().all()

    return RoomsListResponse(
        rooms=[RoomOut(**serialize_room(room, current_user.id)) for room in rooms]
    )


@router.post("/rooms/create", response_model=CreateRoomResponse, status_code=status.HTTP_201_CREATED)
async def create_room(
    payload: CreateRoomRequest,
    response: Response,
    current_user: CurrentUser,
    db: DbSession,
) -> CreateRoomResponse:
    result = await db.execute(select(User).where(User.email == str(payload.receiver_email)))
    receiver = result.scalar_one_or_none()
    if receiver is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recipient not found.")
    if receiver.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot create a room with yourself.",
        )

    try:
        if not payload.is_group:
            room, created = await get_or_create_direct_room(
                db, current_user, receiver, custom_name=payload.name
            )
            response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
            return CreateRoomResponse(room=RoomOut(**serialize_room(room, current_user.id)))

        room = Room(name=payload.name, is_group=True)
        room.user_memberships.extend([
            UserRoom(user_id=current_user.id),
            UserRoom(user_id=receiver.id),
        ])
        db.add(room)
        await db.commit()
        await db.refresh(room)
    except SQLAlchemyError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save room.",
        )

    return CreateRoomResponse(
        room=RoomOut(id=room.id, name=room.name, is_group=True, last_message="")
    )


@router.post("/create-or-get-room", response_model=DirectRoomResponse)
async def create_or_get_room(
    payload: DirectRoomRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> DirectRoomResponse:
    result = await db.execute(select(User).where(User.email == str(payload.email)))
    receiver = result.scalar_one_or_none()
    if receiver is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    if receiver.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot create a room with yourself.",
        )

    try:
        room, _ = await get_or_create_direct_room(db, current_user, receiver)
    except SQLAlchemyError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not create room.",
        )

    return DirectRoomResponse(
        room_id=room.id,
        room=RoomOut(**serialize_room(room, current_user.id)),
    )


@router.post("/send-message", response_model=SendMessageResponse, status_code=status.HTTP_201_CREATED)
async def send_message(
    payload: SendMessageRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> SendMessageResponse:
    msg_dict, error, code = await save_and_broadcast_message(
        db, current_user, payload.room_id, payload.message
    )
    if error is not None or msg_dict is None:
        raise HTTPException(status_code=code, detail=error or "Could not save message.")

    return SendMessageResponse(message=MessageOut(**msg_dict))


@router.get("/rooms/{room_id}/messages", response_model=MessagesListResponse)
async def get_room_messages(
    current_user: CurrentUser,
    db: DbSession,
    room_id: int = Path(..., gt=0),
    limit: int = Query(default=50, ge=1, le=100),
    before_id: int | None = Query(default=None, gt=0),
) -> MessagesListResponse:
    if not await is_room_member(db, current_user.id, room_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not a member of this room.",
        )

    stmt = (
        select(Message)
        .where(Message.room_id == room_id)
        .options(selectinload(Message.author))
        .order_by(Message.id.desc())
        .limit(limit + 1)
    )
    if before_id is not None:
        stmt = stmt.where(Message.id < before_id)

    result = await db.execute(stmt)
    rows = list(result.scalars().all())
    has_more = len(rows) > limit
    rows = rows[:limit]
    rows.reverse()

    return MessagesListResponse(
        messages=[MessageOut(**serialize_message(msg)) for msg in rows],
        has_more=has_more,
    )