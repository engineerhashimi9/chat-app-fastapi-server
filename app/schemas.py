from pydantic import AliasChoices, BaseModel, ConfigDict, EmailStr, Field, field_validator


def _strip_required(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("Field cannot be blank.")
    return stripped


# ---- Auth ----

class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        return _strip_required(v)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, v: object) -> object:
        return v.strip().lower() if isinstance(v, str) else v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, v: object) -> object:
        return v.strip().lower() if isinstance(v, str) else v


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str


class AuthResponse(BaseModel):
    user: UserOut
    token: str


class MeResponse(BaseModel):
    user: UserOut


# ---- Rooms & Messages ----

class RoomOut(BaseModel):
    id: int
    name: str
    is_group: bool = False
    last_message: str = ""
    last_message_at: str | None = None


class RoomsListResponse(BaseModel):
    rooms: list[RoomOut]


class CreateRoomRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    receiver_email: EmailStr = Field(
        ...,
        validation_alias=AliasChoices("receiver_email", "reciver_email"),
    )
    is_group: bool = False

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        return _strip_required(v)

    @field_validator("receiver_email", mode="before")
    @classmethod
    def normalize_email(cls, v: object) -> object:
        return v.strip().lower() if isinstance(v, str) else v


class CreateRoomResponse(BaseModel):
    room: RoomOut


class DirectRoomRequest(BaseModel):
    email: EmailStr

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, v: object) -> object:
        return v.strip().lower() if isinstance(v, str) else v


class DirectRoomResponse(BaseModel):
    room_id: int
    room: RoomOut


class SendMessageRequest(BaseModel):
    room_id: int = Field(..., gt=0)
    message: str = Field(..., min_length=1, max_length=500)

    @field_validator("message")
    @classmethod
    def clean_message(cls, v: str) -> str:
        return _strip_required(v)


class MessageOut(BaseModel):
    id: int
    room_id: int
    author: str
    author_id: int
    message: str
    created_at: str | None = None


class SendMessageResponse(BaseModel):
    message: MessageOut


class MessagesListResponse(BaseModel):
    messages: list[MessageOut]
    has_more: bool


# ---- Contacts ----

class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str


class ContactsListResponse(BaseModel):
    contacts: list[ContactOut]


class CreateContactRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        return _strip_required(v)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, v: object) -> object:
        return v.strip().lower() if isinstance(v, str) else v


class CreateContactResponse(BaseModel):
    contact: ContactOut


class UserExistsRequest(BaseModel):
    email: EmailStr

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, v: object) -> object:
        return v.strip().lower() if isinstance(v, str) else v


class UserExistsResponse(BaseModel):
    exists: bool