from fastapi import BackgroundTasks, Depends
from sqlalchemy import select, update
from sqlalchemy.orm import Session as DBSession
from app import clock
from app.auth.router import router
from app.auth.schemas import EmailRequest, ResetRequest, Status
from app.db import get_db
from app.errors import ApiError
from app.mail import get_mailer
from app.models import Member, Session
from app.security import passwords, tokens

@router.post('/password/forgot', status_code=202, response_model=Status)
def forgot(data: EmailRequest, background: BackgroundTasks, db: DBSession = Depends(get_db), mailer = Depends(get_mailer)):
    email = data.email.strip().lower()
    member = db.scalar(select(Member).where(Member.email == email))
    if member:
        token = tokens.issue(db, member.id, 'reset'); db.commit()
        background.add_task(mailer.send, email, 'reset', token)
    return {'status': 'check_email'}

@router.post('/password/reset', response_model=Status)
def reset(data: ResetRequest, db: DBSession = Depends(get_db)):
    if len(data.password) < 12: raise ApiError(422, 'password_too_short')
    token = tokens.lookup(db, data.token, 'reset')
    if not token: raise ApiError(410, 'token_expired_or_used')
    member = db.get(Member, token.member_id)
    member.password_hash = passwords.hash_password(data.password); token.used_at = clock.now()
    db.execute(update(Session).where(Session.member_id == member.id, Session.revoked_at.is_(None)).values(revoked_at=clock.now()))
    db.commit()
    return {'status': 'password_reset'}
