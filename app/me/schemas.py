from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field


class ProfileUpdate(BaseModel):
    display_name: str = Field(max_length=255)
    timezone: str
    units: Literal['kg', 'lb']


class ProfileResponse(BaseModel):
    display_name: str | None
    timezone: str
    units: Literal['kg', 'lb']
    locale: Literal['es-ES'] = 'es-ES'
    theme: Literal['light', 'dark']


class PreferencesUpdate(BaseModel):
    theme: Literal['light', 'dark']


class PasswordUpdate(BaseModel):
    current_password: str
    new_password: str


class SessionResponse(BaseModel):
    id: UUID
    device: str | None
    created_at: datetime
    current: bool
