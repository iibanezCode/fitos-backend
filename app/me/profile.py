from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from fastapi import Depends
from sqlalchemy.orm import Session
from app.auth.deps import current_member
from app.db import get_db
from app.errors import ApiError
from app.me.router import router
from app.me.schemas import ProfileUpdate, ProfileResponse, PreferencesUpdate
from app.models import Member


def profile_data(member):
    return {key: getattr(member, key) for key in ('display_name', 'timezone', 'units', 'theme')} | {'locale': 'es-ES'}


@router.get('/profile', response_model=ProfileResponse)
def read_profile(member: Member = Depends(current_member)):
    return profile_data(member)


@router.put('/profile', response_model=ProfileResponse)
def update_profile(data: ProfileUpdate, member: Member = Depends(current_member), db: Session = Depends(get_db)):
    name = data.display_name.strip()
    if not name:
        raise ApiError(422, 'blank_display_name')
    try:
        ZoneInfo(data.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise ApiError(422, 'invalid_timezone')
    member.display_name, member.timezone, member.units = name, data.timezone, data.units
    db.commit()
    return profile_data(member)


@router.put('/preferences', response_model=ProfileResponse)
def update_preferences(data: PreferencesUpdate, member: Member = Depends(current_member), db: Session = Depends(get_db)):
    member.theme = data.theme
    db.commit()
    return profile_data(member)
