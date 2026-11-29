from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.models import Contact, User
from app.schemas import (
    ContactOut,
    ContactsListResponse,
    CreateContactRequest,
    CreateContactResponse,
    UserExistsRequest,
    UserExistsResponse,
)
from app.security import CurrentUser, DbSession

router = APIRouter(prefix="/api", tags=["Contacts"])


@router.get("/contacts", response_model=ContactsListResponse)
async def get_contacts(current_user: CurrentUser, db: DbSession) -> ContactsListResponse:
    stmt = select(Contact).where(Contact.user_id == current_user.id).order_by(Contact.name.asc())
    result = await db.execute(stmt)
    contacts = result.scalars().all()

    return ContactsListResponse(
        contacts=[ContactOut.model_validate(c) for c in contacts]
    )


@router.post("/contact/create", response_model=CreateContactResponse, status_code=status.HTTP_201_CREATED)
async def create_contact(
    payload: CreateContactRequest,
    current_user: CurrentUser,
    db: DbSession,
) -> CreateContactResponse:
    email = str(payload.email)
    if email == current_user.email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot add yourself as a contact.",
        )

    contact = Contact(name=payload.name, email=email, user_id=current_user.id)
    db.add(contact)

    try:
        await db.commit()
        await db.refresh(contact)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A contact with this email already exists.",
        )
    except SQLAlchemyError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not save contact.",
        )

    return CreateContactResponse(contact=ContactOut.model_validate(contact))


@router.post("/user-exists", response_model=UserExistsResponse)
async def user_exists(
    payload: UserExistsRequest,
    _current_user: CurrentUser,
    db: DbSession,
) -> UserExistsResponse:
    stmt = select(User.id).where(User.email == str(payload.email))
    result = await db.execute(stmt)
    return UserExistsResponse(exists=result.scalar_one_or_none() is not None)