from sqlalchemy import and_, delete, or_, select
from sqlalchemy.exc import IntegrityError

from app import clock
from app.community import service
from app.community.service import iso
from app.errors import ApiError
from app.models import CommunityBlock, FriendRequest, Friendship, Notification


def blocked_by(db, blocker_id, blocked_id):
    return db.scalar(select(CommunityBlock.id).where(
        CommunityBlock.blocker_id == blocker_id, CommunityBlock.blocked_id == blocked_id)) is not None


def between(db, a, b):
    """True when either member blocked the other."""
    return blocked_by(db, a, b) or blocked_by(db, b, a)


def create(db, member, handle):
    from app.community import friends
    target = friends.member_by_handle(db, handle)
    if target is None:
        raise ApiError(404, 'not_found')
    if target == member.id:
        raise ApiError(422, 'self_block')
    if blocked_by(db, member.id, target):
        return
    now = clock.now()
    db.add(CommunityBlock(blocker_id=member.id, blocked_id=target, created_at=now))
    service.audit(db, 'block_created', service.ensure(db, member).pseudonym, service.pseudonym_of(db, target))
    low, high = friends.pair(member.id, target)
    db.execute(delete(Friendship).where(Friendship.member_low_id == low, Friendship.member_high_id == high))
    # Cancelled (not deleted) so they keep counting toward the request limits.
    for row in db.scalars(select(FriendRequest).where(
            FriendRequest.status == 'pending',
            or_(and_(FriendRequest.sender_id == member.id, FriendRequest.recipient_id == target),
                and_(FriendRequest.sender_id == target, FriendRequest.recipient_id == member.id)))):
        row.status, row.resolved_at = 'cancelled', now
    db.execute(delete(Notification).where(
        Notification.group_name == 'social',
        or_(and_(Notification.member_id == member.id, Notification.actor_id == target),
            and_(Notification.member_id == target, Notification.actor_id == member.id))))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()


def remove(db, member, handle):
    from app.community import friends
    target = friends.member_by_handle(db, handle)
    row = None if target is None else db.scalar(select(CommunityBlock).where(
        CommunityBlock.blocker_id == member.id, CommunityBlock.blocked_id == target))
    if row is None:
        raise ApiError(404, 'not_found')
    db.delete(row)
    service.audit(db, 'block_removed', service.ensure(db, member).pseudonym, service.pseudonym_of(db, target))
    db.commit()


def list_blocks(db, member):
    from app.community import friends
    rows = db.scalars(select(CommunityBlock).where(CommunityBlock.blocker_id == member.id)
                      .order_by(CommunityBlock.created_at.desc(), CommunityBlock.id.desc()))
    return {'items': [{'handle': friends.handle_of(db, r.blocked_id), 'created_at': iso(r.created_at)} for r in rows]}
