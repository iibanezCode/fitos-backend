from fastapi import APIRouter, Body, Depends
from sqlalchemy.orm import Session
from pydantic import BaseModel
from app.auth.deps import current_member
from app.community import service
from app.community.schemas import OwnProfile
from app.db import get_db
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api/community', tags=['community'], dependencies=[Depends(csrf_dependency)])


class HandleBody(BaseModel):
    handle: str


@router.get('/profile', response_model=OwnProfile)
def get_profile(member=Depends(current_member), db: Session = Depends(get_db)):
    return service.serialize(member, service.find(db, member))


@router.put('/profile', response_model=OwnProfile,
            responses={422: {'description': 'invalid_profile, public_profile_disabled or invalid_request'}})
def put_profile(raw=Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    return service.save_profile(db, member, raw)


@router.put('/handle', response_model=OwnProfile,
            responses={409: {'description': 'handle_taken'}, 422: {'description': 'invalid_handle'},
                       429: {'description': 'handle_change_too_soon'}})
def put_handle(body: HandleBody, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.set_handle(db, member, body.handle)
