from pydantic import BaseModel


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
