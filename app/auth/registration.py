from fastapi import BackgroundTasks, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from app import clock
from app.auth.router import router
from app.auth.schemas import Credentials, EmailRequest, TokenRequest, Status
from app.db import get_db
from app.errors import ApiError
from app.mail import get_mailer
from app.models import Member
from app.security import passwords, tokens, throttle

@router.post('/register', status_code=202, response_model=Status)
def register(data: Credentials, background: BackgroundTasks, db: Session = Depends(get_db), mailer = Depends(get_mailer)):
    if len(data.password) < 12: raise ApiError(422, 'password_too_short')
    password_hash = passwords.hash_password(data.password)
    email = data.email.strip().lower()
    if not db.scalar(select(Member).where(Member.email == email)):
        member = Member(email=email, password_hash=password_hash, created_at=clock.now())
        db.add(member)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            return {'status': 'check_email'}
        token = tokens.issue(db, member.id, 'verify'); db.commit()
        background.add_task(mailer.send, email, 'verify', token)
    return {'status': 'check_email'}

@router.post('/verify', response_model=Status)
def verify(data: TokenRequest, db: Session = Depends(get_db)):
    token = tokens.lookup(db, data.token, 'verify')
    if not token: raise ApiError(410, 'token_expired_or_used')
    member = db.get(Member, token.member_id)
    member.email_verified_at = clock.now(); token.used_at = clock.now(); db.commit()
    return {'status': 'verified'}

@router.post('/verify/resend', status_code=202, response_model=Status)
def resend(data: EmailRequest, background: BackgroundTasks, db: Session = Depends(get_db), mailer = Depends(get_mailer)):
    email = data.email.strip().lower()
    wait = throttle.resend_wait(email)
    if wait: raise ApiError(429, 'resend_cooldown', retry_after_s=wait)
    member = db.scalar(select(Member).where(Member.email == email))
    if member and not member.email_verified_at:
        token = tokens.issue(db, member.id, 'verify'); db.commit()
        background.add_task(mailer.send, email, 'verify', token)
    return {'status': 'check_email'}
