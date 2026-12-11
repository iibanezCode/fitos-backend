from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy.orm import Session

from app.auth.deps import current_member
from app.community import notifications
from app.community.schemas import NotificationPage, UnreadCount
from app.db import get_db
from app.errors import ApiError
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api/notifications', tags=['notifications'], dependencies=[Depends(csrf_dependency)])


@router.get('', response_model=NotificationPage, responses={422: {'description': 'invalid_request'}})
def list_notifications(limit: int = Query(notifications.DEFAULT_LIMIT), cursor: str | None = Query(None),
                       member=Depends(current_member), db: Session = Depends(get_db)):
    if not 1 <= limit <= notifications.MAX_LIMIT:
        raise ApiError(422, 'invalid_request')
    return notifications.list_page(db, member, limit, cursor)


@router.get('/unread-count', response_model=UnreadCount)
def get_unread_count(member=Depends(current_member), db: Session = Depends(get_db)):
    return {'unread_count': notifications.unread_count(db, member)}


@router.post('/read', response_model=UnreadCount,
             responses={404: {'description': 'not_found'}, 422: {'description': 'invalid_request'}})
def post_read(raw=Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    return notifications.mark_read(db, member, raw)
