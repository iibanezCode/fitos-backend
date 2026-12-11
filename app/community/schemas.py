from pydantic import BaseModel, Field


class Visibility(BaseModel):
    display_name: str
    bio: str
    streak: str
    weekly_sessions: str


class OwnProfile(BaseModel):
    handle: str | None
    display_name: str | None
    initials: str | None
    bio: str | None
    visibility: Visibility
    handle_changed_at: str | None
    handle_available_from: str | None
    public_profile_enabled: bool


class Counterpart(BaseModel):
    handle: str | None


class SentRequest(BaseModel):
    id: str
    status: str
    to: Counterpart
    created_at: str


class IncomingRequest(BaseModel):
    id: str
    created_at: str
    from_: Counterpart = Field(alias='from')

    model_config = {'populate_by_name': True}


class OutgoingRequest(BaseModel):
    id: str
    to: Counterpart
    created_at: str


class Requests(BaseModel):
    incoming: list[IncomingRequest]
    outgoing: list[OutgoingRequest]


class Accepted(BaseModel):
    handle: str | None
    since: str


class Friend(BaseModel):
    handle: str | None
    since: str
    profile: dict


class Friends(BaseModel):
    items: list[Friend]


class SeenProfile(BaseModel):
    handle: str
    relation: str
    display_name: str | None = None
    initials: str | None = None
    bio: str | None = None
    streak_weeks: int | None = None
    sessions_this_week: int | None = None


class Preview(BaseModel):
    as_: str = Field(alias='as')
    visible: bool
    profile: dict | None

    model_config = {'populate_by_name': True}


class BlockItem(BaseModel):
    handle: str | None
    created_at: str


class Blocks(BaseModel):
    items: list[BlockItem]


class Notification(BaseModel):
    id: str
    type: str
    group: str
    created_at: str
    read: bool
    payload: dict


class NotificationPage(BaseModel):
    items: list[Notification]
    next_cursor: str | None
    unread_count: int


class UnreadCount(BaseModel):
    unread_count: int


class Created(BaseModel):
    id: str
