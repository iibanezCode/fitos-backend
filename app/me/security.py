from uuid import UUID
from fastapi import Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session as DBSession
from app import clock
from app.auth.deps import current_session
from app.config import settings
from app.db import get_db
from app.errors import ApiError
from app.me.router import router
from app.me.schemas import PasswordUpdate, SessionResponse
from app.models import Member, Session
from app.security import passwords


def active_sessions(db, member_id):
    return db.scalars(select(Session).where(
        Session.member_id == member_id,
        Session.revoked_at.is_(None),
        Session.expires_at > clock.now(),
    ).order_by(Session.created_at.desc(), Session.id.desc())).all()


@router.post('/password', status_code=204)
def change_password(data: PasswordUpdate, current: Session = Depends(current_session), db: DBSession = Depends(get_db)):
    if len(data.new_password) < 12:
        raise ApiError(422, 'password_too_short')
    member = db.get(Member, current.member_id)
    if not passwords.verify_password(data.current_password, member.password_hash):
        raise ApiError(403, 'wrong_current_password')
    member.password_hash = passwords.hash_password(data.new_password)
    now = clock.now()
    for row in active_sessions(db, member.id):
        if row.id != current.id:
            row.revoked_at = now
    db.commit()


@router.get('/sessions', response_model=list[SessionResponse])
def list_sessions(current: Session = Depends(current_session), db: DBSession = Depends(get_db)):
    return [dict(id=row.id, device=row.device, created_at=clock.aware(row.created_at), current=row.id == current.id)
            for row in active_sessions(db, current.member_id)]


@router.delete('/sessions/{session_id}', status_code=204)
def end_session(session_id: UUID, response: Response, current: Session = Depends(current_session), db: DBSession = Depends(get_db)):
    row = db.get(Session, session_id)
    if not row or row.member_id != current.member_id:
        raise ApiError(404, 'not_found')
    row.revoked_at = clock.now()
    db.commit()
    if row.id == current.id:
        # Return only deletion cookies, discarding a token rotated by the dependency.
        response = Response(status_code=204)
        response.delete_cookie('fitos_session', secure=settings.cookie_secure, httponly=True, samesite='lax')
        response.delete_cookie('fitos_csrf', secure=settings.cookie_secure, samesite='lax')
        return response
