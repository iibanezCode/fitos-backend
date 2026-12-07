from datetime import timedelta
from fastapi import Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session as DBSession
from app import clock
from app.auth.router import router
from app.auth.schemas import Credentials, MemberResponse
from app.auth.deps import current_member, find_session, member_data, set_session_cookie
from app.config import settings
from app.db import get_db
from app.errors import ApiError
from app.models import Member, Session
from app.security import passwords, throttle, tokens

@router.post('/login')
def login(data: Credentials, request: Request, response: Response, db: DBSession = Depends(get_db)):
    email = data.email.strip().lower()
    if not throttle.login_allowed((request.client.host if request.client else '', email)): raise ApiError(429, 'rate_limited')
    member = db.scalar(select(Member).where(Member.email == email))
    valid = passwords.verify_password(data.password, member.password_hash) if member else passwords.dummy_verify(data.password)
    if not member or not valid: raise ApiError(401, 'invalid_credentials')
    if not member.email_verified_at: raise ApiError(403, 'email_unverified')
    token = tokens.new_token(); now = clock.now()
    db.add(Session(member_id=member.id, token_hash=tokens.hash_token(token), rotated_at=now, created_at=now, expires_at=now+timedelta(days=30), device=request.headers.get('user-agent', '')[:255] or None)); db.commit()
    set_session_cookie(response, token, 30*24*60*60)
    response.set_cookie('fitos_csrf', tokens.new_token(), httponly=False, samesite='lax', secure=settings.cookie_secure, max_age=30*24*60*60)
    return {'member': member_data(member)}

@router.post('/logout', status_code=204)
def logout(request: Request, response: Response, db: DBSession = Depends(get_db)):
    row = find_session(db, request.cookies.get('fitos_session'))
    if row: row.revoked_at = clock.now(); db.commit()
    response.delete_cookie('fitos_session', secure=settings.cookie_secure, httponly=True, samesite='lax')
    response.delete_cookie('fitos_csrf', secure=settings.cookie_secure, samesite='lax')

@router.get('/me', response_model=MemberResponse)
def me(member: Member = Depends(current_member)):
    return member_data(member)
