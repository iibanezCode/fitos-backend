from datetime import timedelta
from fastapi import Depends, Request, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session as DBSession
from app import clock
from app.config import settings
from app.db import get_db
from app.errors import ApiError
from app.models import Member, Session
from app.security.tokens import hash_token, new_token

def find_session(db, token):
    if not token: return None
    hashed = hash_token(token)
    row = db.scalar(select(Session).where(or_(Session.token_hash == hashed, Session.previous_token_hash == hashed)))
    now = clock.now()
    if not row or row.revoked_at or clock.aware(row.expires_at) <= now: return None
    if row.previous_token_hash == hashed and clock.aware(row.rotated_at) + timedelta(seconds=60) <= now: return None
    return row

def set_session_cookie(response, token, max_age):
    response.set_cookie('fitos_session', token, httponly=True, samesite='lax', secure=settings.cookie_secure, max_age=max_age)

def current_session(request: Request, response: Response, db: DBSession = Depends(get_db)):
    token = request.cookies.get('fitos_session')
    row = find_session(db, token)
    if not row: raise ApiError(401, 'unauthenticated')
    now = clock.now()
    if row.token_hash == hash_token(token) and clock.aware(row.rotated_at) + timedelta(minutes=15) <= now:
        new = new_token(); row.previous_token_hash = row.token_hash; row.token_hash = hash_token(new); row.rotated_at = now
        db.commit(); set_session_cookie(response, new, int((clock.aware(row.expires_at)-now).total_seconds()))
    return row


def current_member(row: Session = Depends(current_session), db: DBSession = Depends(get_db)):
    member = db.get(Member, row.member_id)
    if member.account_type == 'professional': raise ApiError(403, 'not_a_member')
    return member


def current_professional(row: Session = Depends(current_session), db: DBSession = Depends(get_db)):
    member = db.get(Member, row.member_id)
    if member.account_type != 'professional': raise ApiError(403, 'not_a_professional')
    return member

def member_data(member):
    return {'id':str(member.id), 'email':member.email, 'display_name':member.display_name, 'onboarded':member.display_name is not None}


def optional_member(request: Request, db: DBSession = Depends(get_db)):
    row = find_session(db, request.cookies.get('fitos_session'))
    member = db.get(Member, row.member_id) if row else None
    return None if member is not None and member.account_type == 'professional' else member
