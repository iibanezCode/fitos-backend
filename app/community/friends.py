import math
import uuid
from datetime import timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from app import clock
from app.community import blocks, notifications
from app.community.service import find, iso
from app.errors import ApiError
from app.models import CommunityProfile, FriendRequest, Friendship

DAILY_LIMIT, DAILY_WINDOW = 10, timedelta(hours=24)
TARGET_LIMIT, TARGET_WINDOW = 3, timedelta(days=30)
FRIEND_LIMIT = 100


def not_found():
    return ApiError(404, 'not_found')


def own_handle(db, member):
    row = find(db, member)
    return row.handle if row else None


def handle_of(db, member_id):
    return db.scalar(select(CommunityProfile.handle).where(CommunityProfile.member_id == member_id))


def member_by_handle(db, handle):
    return db.scalar(select(CommunityProfile.member_id).where(CommunityProfile.handle == handle.lower()))


def pair(a, b):
    return (a, b) if a.int < b.int else (b, a)


def friend_count(db, member_id):
    return db.scalar(select(func.count()).select_from(Friendship).where(
        or_(Friendship.member_low_id == member_id, Friendship.member_high_id == member_id)))


def are_friends(db, a, b):
    low, high = pair(a, b)
    return db.scalar(select(Friendship.id).where(
        Friendship.member_low_id == low, Friendship.member_high_id == high)) is not None


def retry_after(oldest, window):
    return max(1, math.ceil((clock.aware(oldest) + window - clock.now()).total_seconds()))


def check_limits(db, sender_id, recipient_id):
    now = clock.now()
    recent = list(db.scalars(select(FriendRequest.created_at).where(
        FriendRequest.sender_id == sender_id, FriendRequest.created_at > now - DAILY_WINDOW
    ).order_by(FriendRequest.created_at.desc()).limit(DAILY_LIMIT)))
    if len(recent) >= DAILY_LIMIT:
        raise ApiError(429, 'rate_limited', scope='daily', retry_after_s=retry_after(recent[-1], DAILY_WINDOW))
    to_target = list(db.scalars(select(FriendRequest.created_at).where(
        FriendRequest.sender_id == sender_id, FriendRequest.recipient_id == recipient_id,
        FriendRequest.created_at > now - TARGET_WINDOW
    ).order_by(FriendRequest.created_at.desc()).limit(TARGET_LIMIT)))
    if len(to_target) >= TARGET_LIMIT:
        raise ApiError(429, 'rate_limited', scope='target', retry_after_s=retry_after(to_target[-1], TARGET_WINDOW))


def pending(db, sender_id, recipient_id):
    return db.scalar(select(FriendRequest).where(
        FriendRequest.sender_id == sender_id, FriendRequest.recipient_id == recipient_id,
        FriendRequest.status == 'pending'))


def send_request(db, member, raw):
    handle = raw.lower()
    mine = own_handle(db, member)
    if mine is None:
        raise ApiError(409, 'handle_required')
    if handle == mine:
        raise ApiError(422, 'self_request')
    target = member_by_handle(db, handle)
    if target is None:
        raise not_found()
    if blocks.blocked_by(db, target, member.id):
        raise not_found()
    if blocks.blocked_by(db, member.id, target):
        raise ApiError(409, 'blocked')
    if are_friends(db, member.id, target):
        raise ApiError(409, 'already_friends')
    existing = pending(db, member.id, target)
    if existing is not None:
        raise ApiError(409, 'request_exists', id=str(existing.id))
    incoming = pending(db, target, member.id)
    if incoming is not None:
        raise ApiError(409, 'request_incoming', id=str(incoming.id))
    if friend_count(db, member.id) >= FRIEND_LIMIT or friend_count(db, target) >= FRIEND_LIMIT:
        raise ApiError(409, 'friend_limit')
    check_limits(db, member.id, target)
    row = FriendRequest(sender_id=member.id, recipient_id=target, status='pending', created_at=clock.now())
    db.add(row)
    try:
        db.flush()
        notifications.notify(db, target, member.id, 'friend_request_received', row.id)
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = pending(db, member.id, target)
        raise ApiError(409, 'request_exists', id=str(existing.id) if existing else None)
    return {'id': str(row.id), 'status': 'pending', 'to': {'handle': handle}, 'created_at': iso(row.created_at)}


def list_requests(db, member):
    def rows(column, other):
        found = db.execute(select(FriendRequest).where(column == member.id, FriendRequest.status == 'pending')
                           .order_by(FriendRequest.created_at.desc())).scalars()
        return [(r, handle_of(db, getattr(r, other))) for r in found]
    return {
        'incoming': [{'id': str(r.id), 'from': {'handle': h}, 'created_at': iso(r.created_at)}
                     for r, h in rows(FriendRequest.recipient_id, 'sender_id')],
        'outgoing': [{'id': str(r.id), 'to': {'handle': h}, 'created_at': iso(r.created_at)}
                     for r, h in rows(FriendRequest.sender_id, 'recipient_id')],
    }


def load(db, request_id, member, role):
    try:
        key = uuid.UUID(request_id)
    except ValueError:
        raise not_found()
    row = db.get(FriendRequest, key)
    if row is None or getattr(row, role) != member.id:
        raise not_found()
    # The recipient is never told a request was cancelled and the sender never that one was declined.
    if (role == 'recipient_id' and row.status == 'cancelled') or (role == 'sender_id' and row.status == 'declined'):
        raise not_found()
    if row.status != 'pending':
        raise ApiError(409, 'not_pending')
    return row


def accept(db, member, request_id):
    row = load(db, request_id, member, 'recipient_id')
    if friend_count(db, row.sender_id) >= FRIEND_LIMIT or friend_count(db, member.id) >= FRIEND_LIMIT:
        raise ApiError(409, 'friend_limit')
    now = clock.now()
    low, high = pair(row.sender_id, row.recipient_id)
    row.status, row.resolved_at = 'accepted', now
    db.add(Friendship(member_low_id=low, member_high_id=high, since=now))
    notifications.notify(db, row.sender_id, member.id, 'friend_request_accepted', row.id)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, 'not_pending')
    return {'handle': handle_of(db, row.sender_id), 'since': iso(now)}


def resolve(db, member, request_id, role, status):
    row = load(db, request_id, member, role)
    row.status, row.resolved_at = status, clock.now()
    db.commit()


def list_friends(db, member):
    from app.community import profiles
    found = db.execute(select(Friendship).where(
        or_(Friendship.member_low_id == member.id, Friendship.member_high_id == member.id))).scalars()
    items = []
    for f in found:
        other = f.member_high_id if f.member_low_id == member.id else f.member_low_id
        row = db.scalar(select(CommunityProfile).where(CommunityProfile.member_id == other))
        shared = profiles.project(db, row, 'friend') if row is not None else None
        items.append({'handle': row.handle if row else None, 'since': iso(f.since), 'profile': shared or {}})
    return {'items': sorted(items, key=lambda i: i['handle'] or '')}


def remove_friend(db, member, handle):
    target = member_by_handle(db, handle)
    if target is None:
        raise not_found()
    low, high = pair(member.id, target)
    row = db.scalar(select(Friendship).where(Friendship.member_low_id == low, Friendship.member_high_id == high))
    if row is None:
        raise not_found()
    db.delete(row)
    db.commit()
