from urllib.parse import urlsplit
from fastapi import Depends, Request
from app.db import get_db
from app.config import settings
from app.errors import ApiError
import secrets

def csrf(request: Request, db):
    origin = request.headers.get('origin')
    if not origin:
        ref = urlsplit(request.headers.get('referer', ''))
        origin = f'{ref.scheme}://{ref.netloc}' if ref.scheme and ref.netloc else None
    if origin not in settings.allowed_origins:
        raise ApiError(403, 'csrf_failed')
    from app.auth.deps import find_session
    if request.url.path == '/api/auth/logout' and find_session(db, request.cookies.get('fitos_session')):
        cookie = request.cookies.get('fitos_csrf', '')
        header = request.headers.get('x-csrf-token', '')
        if not cookie or not header or not secrets.compare_digest(cookie, header):
            raise ApiError(403, 'csrf_failed')


def csrf_dependency(request: Request, db = Depends(get_db)):
    if request.method in ('GET', 'HEAD', 'OPTIONS'):
        return
    # Reuse the origin policy without changing the auth route policy.
    csrf(request, db)
    from app.auth.deps import find_session
    if find_session(db, request.cookies.get('fitos_session')):
        cookie = request.cookies.get('fitos_csrf', '')
        header = request.headers.get('x-csrf-token', '')
        if not cookie or not header or not secrets.compare_digest(cookie, header):
            raise ApiError(403, 'csrf_failed')
