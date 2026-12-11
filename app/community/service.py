import re
import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import clock
from app.config import settings
from app.errors import ApiError
from app.models import CommunityAuditEvent, CommunityProfile

RESERVED = frozenset(
    'admin administrator root support help fitos api app u me www mail null undefined system staff moderator '
    'security privacy terms about login logout register settings status hoy entreno progreso nutricion asistente '
    'comunidad community ajustes notificaciones importar'.split())
FIELDS = ('display_name', 'bio', 'streak', 'weekly_sessions')
VALUES = ('private', 'friends', 'public')
BIO_MAX = 160
CHANGE_DAYS = 30
FORMAT = re.compile(r'[a-z][a-z0-9_-]*')


def iso(value):
    if value is None:
        return None
    return clock.aware(value).strftime('%Y-%m-%dT%H:%M:%SZ')


def validate_handle(handle):
    if not 3 <= len(handle) <= 30:
        raise ApiError(422, 'invalid_handle', reason='length')
    if not FORMAT.fullmatch(handle):
        raise ApiError(422, 'invalid_handle', reason='format')
    if handle in RESERVED:
        raise ApiError(422, 'invalid_handle', reason='reserved')


def find(db, member):
    return db.scalar(select(CommunityProfile).where(CommunityProfile.member_id == member.id))


def ensure(db, member):
    row = find(db, member)
    if row is None:
        row = CommunityProfile(member_id=member.id, pseudonym=uuid.uuid4().hex)
        db.add(row)
        db.flush()
    return row


def pseudonym_of(db, member_id):
    return db.scalar(select(CommunityProfile.pseudonym).where(CommunityProfile.member_id == member_id))


def audit(db, event, actor, target=None):
    """Add an audit event holding pseudonyms only; the caller commits."""
    db.add(CommunityAuditEvent(event=event, at=clock.now(), actor=actor, target=target))


def initials(member, handle):
    words = (member.display_name or '').split()
    if words:
        return ''.join(w[0] for w in words[:2]).upper()
    return handle[0].upper() if handle else None


def available_from(row):
    if row is None or row.handle_changed_at is None:
        return None
    moment = clock.aware(row.handle_changed_at) + timedelta(days=CHANGE_DAYS)
    return moment if moment > clock.now() else None


def serialize(member, row):
    handle = row.handle if row else None
    visibility = {f: getattr(row, f'vis_{f}') if row else 'private' for f in FIELDS}
    return {
        'handle': handle, 'display_name': member.display_name, 'initials': initials(member, handle),
        'bio': row.bio if row else None, 'visibility': visibility,
        'handle_changed_at': iso(row.handle_changed_at) if row else None,
        'handle_available_from': iso(available_from(row)),
        'public_profile_enabled': settings.public_profile_enabled,
    }


def set_handle(db, member, raw):
    handle = raw.lower()
    validate_handle(handle)
    row = find(db, member)
    if row is not None and row.handle == handle:
        return serialize(member, row)
    if row is not None and row.handle is not None:
        moment = available_from(row)
        if moment is not None:
            raise ApiError(429, 'handle_change_too_soon', available_from=iso(moment))
    if db.scalar(select(CommunityProfile.id).where(CommunityProfile.handle == handle)) is not None:
        raise ApiError(409, 'handle_taken')
    row = ensure(db, member)
    if row.handle is not None:
        row.handle_changed_at = clock.now()
    row.handle = handle
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, 'handle_taken')
    return serialize(member, row)


def save_profile(db, member, raw):
    if not isinstance(raw, dict) or set(raw) - {'bio', 'visibility'}:
        raise ApiError(422, 'invalid_request')
    fields, bio, set_bio = [], None, 'bio' in raw
    if set_bio:
        value = raw['bio']
        if value is not None and not isinstance(value, str):
            raise ApiError(422, 'invalid_request')
        bio = (value or '').strip() or None
        if bio is not None and len(bio) > BIO_MAX:
            fields.append({'field': 'bio', 'code': 'too_long'})
    visibility = raw.get('visibility', {})
    if not isinstance(visibility, dict) or set(visibility) - set(FIELDS):
        raise ApiError(422, 'invalid_request')
    for key in FIELDS:
        if key in visibility and (not isinstance(visibility[key], str) or visibility[key] not in VALUES):
            fields.append({'field': f'visibility.{key}', 'code': 'invalid_value'})
    if fields:
        raise ApiError(422, 'invalid_profile', fields=fields)
    if 'public' in visibility.values() and not settings.public_profile_enabled:
        raise ApiError(422, 'public_profile_disabled')
    row = ensure(db, member)
    changed = False
    for key, value in visibility.items():
        if getattr(row, f'vis_{key}') != value:
            setattr(row, f'vis_{key}', value)
            changed = True
    if set_bio:
        row.bio = bio
    if changed:
        db.add(CommunityAuditEvent(event='visibility_changed', at=clock.now(), actor=row.pseudonym))
    db.commit()
    return serialize(member, row)
