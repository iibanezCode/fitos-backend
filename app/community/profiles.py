from sqlalchemy import select

from app.community import blocks, friends
from app.community.service import initials
from app.config import settings
from app.models import CommunityProfile, Member

SHOWN_TO = {'friend': ('friends', 'public'), 'none': ('public',)}


def relation(db, viewer_id, owner_id):
    if viewer_id is None:
        return 'none'
    if viewer_id == owner_id:
        return 'self'
    return 'friend' if friends.are_friends(db, viewer_id, owner_id) else 'none'


def effective(stored):
    """A stored public value behaves as friends while the public flag is off."""
    return 'friends' if stored == 'public' and not settings.public_profile_enabled else stored


def shown(row, field, rel):
    if rel == 'self':
        return True
    return effective(getattr(row, f'vis_{field}')) in SHOWN_TO[rel]


def by_handle(db, handle):
    return db.scalar(select(CommunityProfile).where(CommunityProfile.handle == handle.lower()))


def project(db, row, rel):
    """Allowlisted fields that `rel` may see; None when a non-owner would see nothing."""
    from app.progress import streak
    from app.progress.service import week_progress
    owner = db.get(Member, row.member_id)
    body = {}
    if shown(row, 'display_name', rel):
        body['display_name'] = owner.display_name
        body['initials'] = initials(owner, row.handle)
    if shown(row, 'bio', rel):
        body['bio'] = row.bio
    if shown(row, 'streak', rel):
        body['streak_weeks'] = streak.streak(db, owner)[0]
    if shown(row, 'weekly_sessions', rel):
        body['sessions_this_week'] = week_progress(db, owner)['sessions']
    if not body and rel != 'self':
        return None
    return body


def seen_by(db, row, rel, viewer_id=None):
    """Body of GET /community/profiles/{handle} for a viewer, or None for not-found (no handle: none).

    A block in either direction between the viewer and the owner is a not-found.
    """
    if row is None or row.handle is None:
        return None
    if viewer_id is not None and viewer_id != row.member_id and blocks.between(db, viewer_id, row.member_id):
        return None
    body = project(db, row, rel)
    if body is None:
        return None
    return {'handle': row.handle, 'relation': rel, **body}
