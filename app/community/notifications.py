import base64
import uuid
from datetime import datetime

from sqlalchemy import and_, func, or_, select

from app import clock
from app.community.service import iso
from app.errors import ApiError
from app.models import Notification

SOCIAL = 'social'
DEFAULT_LIMIT, MAX_LIMIT, MAX_IDS = 20, 50, 50


def notify(db, member_id, actor_id, type_, request_id=None):
    """Add a social notification; the caller commits."""
    db.add(Notification(member_id=member_id, actor_id=actor_id, type=type_, group_name=SOCIAL,
                        request_id=request_id, is_read=False, created_at=clock.now()))


def unread_count(db, member):
    return db.scalar(select(func.count()).select_from(Notification).where(
        Notification.member_id == member.id, Notification.is_read.is_(False)))


def serialize(db, row):
    from app.community import friends
    handle = friends.handle_of(db, row.actor_id) if row.actor_id else None
    payload = {'handle': handle}
    if row.type == 'friend_request_received':
        payload = {'request_id': str(row.request_id), 'handle': handle}
    return {'id': str(row.id), 'type': row.type, 'group': row.group_name, 'created_at': iso(row.created_at),
            'read': bool(row.is_read), 'payload': payload}


def encode(row):
    stamp = clock.aware(row.created_at).isoformat(timespec='microseconds')
    return base64.urlsafe_b64encode(f'{stamp}|{row.id}'.encode()).decode().rstrip('=')


def decode(cursor):
    try:
        raw = base64.urlsafe_b64decode(cursor + '=' * (-len(cursor) % 4)).decode()
        stamp, key = raw.split('|')
        return clock.aware(datetime.fromisoformat(stamp)), uuid.UUID(key)
    except (ValueError, UnicodeDecodeError):
        raise ApiError(422, 'invalid_request')


def list_page(db, member, limit, cursor):
    query = select(Notification).where(Notification.member_id == member.id)
    if cursor is not None:
        at, key = decode(cursor)
        query = query.where(or_(Notification.created_at < at, and_(Notification.created_at == at, Notification.id < key)))
    rows = list(db.scalars(query.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit + 1)))
    page = rows[:limit]
    return {'items': [serialize(db, r) for r in page],
            'next_cursor': encode(page[-1]) if len(rows) > limit else None,
            'unread_count': unread_count(db, member)}


def mark_read(db, member, raw):
    if not isinstance(raw, dict):
        raise ApiError(422, 'invalid_request')
    has_ids, has_all = 'ids' in raw, 'all' in raw
    if has_ids == has_all or set(raw) - {'ids', 'all'}:
        raise ApiError(422, 'invalid_request')
    if has_all:
        if raw['all'] is not True:
            raise ApiError(422, 'invalid_request')
        for row in db.scalars(select(Notification).where(Notification.member_id == member.id,
                                                         Notification.is_read.is_(False))):
            row.is_read = True
    else:
        ids = raw['ids']
        if not isinstance(ids, list) or not 1 <= len(ids) <= MAX_IDS or not all(isinstance(i, str) for i in ids):
            raise ApiError(422, 'invalid_request')
        keys = set()
        for value in ids:
            try:
                keys.add(uuid.UUID(value))
            except ValueError:
                raise ApiError(404, 'not_found')
        rows = list(db.scalars(select(Notification).where(Notification.member_id == member.id,
                                                          Notification.id.in_(keys))))
        if len(rows) != len(keys):
            raise ApiError(404, 'not_found')
        for row in rows:
            row.is_read = True
    db.commit()
    return {'unread_count': unread_count(db, member)}
