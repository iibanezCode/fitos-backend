import hashlib
import secrets
from datetime import timedelta
from sqlalchemy import select, update
from app import clock
from app.models import EmailToken

def new_token(): return secrets.token_urlsafe(32)
def hash_token(value): return hashlib.sha256(value.encode()).hexdigest()
def issue(db, member_id, purpose):
    now = clock.now()
    db.execute(update(EmailToken).where(EmailToken.member_id == member_id, EmailToken.purpose == purpose, EmailToken.used_at.is_(None)).values(used_at=now))
    token = new_token()
    db.add(EmailToken(member_id=member_id, purpose=purpose, token_hash=hash_token(token), expires_at=now + timedelta(hours=24 if purpose == 'verify' else 1), created_at=now))
    return token

def lookup(db, token, purpose):
    row = db.scalar(select(EmailToken).where(EmailToken.token_hash == hash_token(token), EmailToken.purpose == purpose).with_for_update())
    if not row or row.used_at or clock.aware(row.expires_at) <= clock.now(): return None
    return row
