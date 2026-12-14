"""Invitations, relations, grants, authorization and audit of professional collaboration."""
import uuid
from datetime import timedelta
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from app import clock
from app.errors import ApiError
from app.models import Member, ProAuditEvent, ProGrant, ProInvitation, ProRelation
from app.pro import rules
from app.security import passwords, tokens

new_token = tokens.new_token
NO_NAME = 'Sin nombre'


def iso(value):
    return None if value is None else clock.aware(value).isoformat().replace('+00:00', 'Z')


def parse_id(value):
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


# Audit

def record_event(db, member_id, kind, name, professional_id=None, scope=None):
    """One audit event; it never carries a health value."""
    db.add(ProAuditEvent(member_id=member_id, professional_id=professional_id, professional_name=name,
                         kind=kind, scope=scope, at=clock.now()))


def event_body(event):
    return {'id': str(event.id), 'at': iso(event.at), 'kind': event.kind,
            'professional': {'name': event.professional_name}, 'scope': event.scope}


def list_events(db, member, cursor):
    try:
        offset = int(cursor) if cursor else 0
    except ValueError:
        raise ApiError(422, 'invalid_request')
    if offset < 0:
        raise ApiError(422, 'invalid_request')
    page = 50
    rows = list(db.scalars(select(ProAuditEvent).where(ProAuditEvent.member_id == member.id)
                           .order_by(ProAuditEvent.at.desc(), ProAuditEvent.id.desc()).offset(offset).limit(page + 1)))
    more = len(rows) > page
    return {'items': [event_body(e) for e in rows[:page]], 'next': str(offset + page) if more else None}


# Invitations

def professional_for(db, email):
    return db.scalar(select(Member).where(Member.email == email, Member.account_type == 'professional'))


def display_name(db, invitation):
    pro = professional_for(db, invitation.email)
    return (pro.display_name if pro is not None and pro.display_name else None) or invitation.email


def is_expired(invitation):
    return invitation.status == 'expired' or (
        invitation.status == 'pending' and clock.aware(invitation.expires_at) <= clock.now())


def status_of(invitation):
    return 'expired' if is_expired(invitation) else invitation.status


def sweep(db):
    """Persist pending invitations past their limit as expired and audit each once."""
    now = clock.now()
    for row in db.scalars(select(ProInvitation).where(ProInvitation.status == 'pending')):
        if clock.aware(row.expires_at) <= now:
            row.status, row.resolved_at = 'expired', now
            record_event(db, row.member_id, 'invitation_expired', display_name(db, row))
    db.flush()


def invitation_body(invitation):
    return {'id': str(invitation.id), 'email': invitation.email, 'scopes': list(invitation.scopes),
            'status': status_of(invitation), 'expires_at': iso(invitation.expires_at),
            'created_at': iso(invitation.created_at)}


def create_invitation(db, member, email, scopes):
    email = rules.normalize_email(email)
    if not rules.valid_email(email) or email == member.email:
        raise ApiError(422, 'invalid_invitation', field='email')
    parsed = rules.parse_scopes(scopes)
    if parsed is None:
        raise ApiError(422, 'invalid_invitation', field='scopes')
    sweep(db)
    pending = db.scalar(select(ProInvitation).where(
        ProInvitation.member_id == member.id, ProInvitation.email == email, ProInvitation.status == 'pending'))
    if pending is not None:
        raise ApiError(409, 'invitation_pending')
    pro = professional_for(db, email)
    if pro is not None and db.scalar(select(ProRelation).where(
            ProRelation.member_id == member.id, ProRelation.professional_id == pro.id, ProRelation.status == 'active')):
        raise ApiError(409, 'relation_active')
    now = clock.now()
    token = new_token()
    row = ProInvitation(member_id=member.id, email=email, scopes=parsed, status='pending',
                        token_hash=tokens.hash_token(token), created_at=now,
                        expires_at=now + timedelta(days=rules.INVITATION_DAYS))
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, 'invitation_pending')
    record_event(db, member.id, 'invitation_created', display_name(db, row), pro.id if pro else None)
    db.commit()
    return row, token


def send_invitation(mailer, member, invitation, token):
    """Email the invited address after the invitation is stored; a failed send never undoes it.

    The message carries the member's name, the link and the expiry date only.
    """
    try:
        mailer.send_invitation(invitation.email, member.display_name or NO_NAME, token, clock.aware(invitation.expires_at))
    except Exception:
        return False
    return True


def list_invitations(db, member):
    sweep(db); db.commit()
    rows = db.scalars(select(ProInvitation).where(ProInvitation.member_id == member.id)
                      .order_by(ProInvitation.created_at.desc(), ProInvitation.id.desc()))
    return {'items': [invitation_body(r) for r in rows]}


def own_invitation(db, member, invitation_id):
    key = parse_id(invitation_id)
    row = db.get(ProInvitation, key) if key else None
    if row is None or row.member_id != member.id:
        raise ApiError(404, 'not_found')
    return row


def revoke_invitation(db, member, invitation_id):
    sweep(db)
    row = own_invitation(db, member, invitation_id)
    if row.status != 'pending':
        db.commit()
        raise ApiError(410, 'invitation_unavailable')
    row.status, row.resolved_at = 'revoked', clock.now()
    pro = professional_for(db, row.email)
    record_event(db, member.id, 'invitation_revoked', display_name(db, row), pro.id if pro else None)
    db.commit()
    return invitation_body(row)


def find_by_token(db, token):
    if not isinstance(token, str) or not token:
        return None
    return db.scalar(select(ProInvitation).where(ProInvitation.token_hash == tokens.hash_token(token)))


def link_body(db, invitation):
    member = db.get(Member, invitation.member_id)
    return {'id': str(invitation.id), 'status': status_of(invitation), 'member_name': member.display_name or NO_NAME,
            'scopes': list(invitation.scopes), 'expires_at': iso(invitation.expires_at),
            'invited_email': invitation.email, 'account_exists': professional_for(db, invitation.email) is not None
            or db.scalar(select(Member.id).where(Member.email == invitation.email)) is not None}


def signup(db, token, name, password, specialty):
    sweep(db)
    row = find_by_token(db, token)
    if row is None or row.status in ('revoked', 'declined', 'accepted'):
        db.commit()
        raise ApiError(404, 'not_found')
    if db.scalar(select(Member.id).where(Member.email == row.email)) is not None:
        raise ApiError(404, 'not_found')
    if is_expired(row):
        db.commit()
        raise ApiError(410, 'invitation_unavailable')
    if specialty not in rules.SPECIALTIES:
        raise ApiError(422, 'invalid_specialty')
    if (not isinstance(name, str) or not name.strip() or len(name.strip()) > 255
            or not isinstance(password, str) or len(password) < rules.MIN_PASSWORD):
        raise ApiError(422, 'invalid_request')
    now = clock.now()
    pro = Member(email=row.email, password_hash=passwords.hash_password(password), email_verified_at=now,
                 display_name=name.strip(), account_type='professional', specialty=specialty, created_at=now)
    db.add(pro)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ApiError(404, 'not_found')
    db.commit()
    return pro


def professional_body(pro):
    return {'name': pro.display_name, 'email': pro.email, 'specialty': pro.specialty,
            'email_verified': pro.email_verified_at is not None}


# Relations and grants

def grants_of(db, relation):
    found = {g.scope for g in db.scalars(select(ProGrant).where(ProGrant.relation_id == relation.id))}
    return [s for s in rules.SCOPES if s in found]


def relation_body(db, relation):
    pro = db.get(Member, relation.professional_id)
    return {'id': str(relation.id), 'professional': {'name': pro.display_name, 'specialty': pro.specialty},
            'scopes': grants_of(db, relation), 'status': relation.status, 'started_at': iso(relation.started_at),
            'ended_at': iso(relation.ended_at), 'ended_by': relation.ended_by}


def list_relations(db, member):
    rows = db.scalars(select(ProRelation).where(ProRelation.member_id == member.id)
                      .order_by(ProRelation.started_at.desc(), ProRelation.id.desc()))
    return {'items': [relation_body(db, r) for r in rows]}


def active_count(db, professional):
    return db.scalar(select(func.count()).select_from(ProRelation).where(
        ProRelation.professional_id == professional.id, ProRelation.status == 'active'))


def addressed_invitation(db, professional, invitation_id):
    key = parse_id(invitation_id)
    row = db.get(ProInvitation, key) if key else None
    if row is None:
        raise ApiError(404, 'not_found')
    return row


def accept_invitation(db, professional, invitation_id, link_account):
    sweep(db)
    row = addressed_invitation(db, professional, invitation_id)
    if row.status != 'pending':
        db.commit()
        raise ApiError(410, 'invitation_unavailable')
    mismatch = row.email != professional.email.lower()
    if mismatch and not link_account:
        raise ApiError(409, 'email_mismatch')
    if active_count(db, professional) >= rules.CLIENT_LIMIT:
        raise ApiError(409, 'client_limit')
    now = clock.now()
    relation = ProRelation(member_id=row.member_id, professional_id=professional.id, invitation_id=row.id,
                           status='active', started_at=now)
    db.add(relation)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, 'relation_active')
    for scope in row.scopes:
        db.add(ProGrant(relation_id=relation.id, scope=scope))
    row.status, row.resolved_at, row.professional_id = 'accepted', now, professional.id
    if mismatch:
        record_event(db, row.member_id, 'account_linked', professional.display_name, professional.id)
    record_event(db, row.member_id, 'invitation_accepted', professional.display_name, professional.id)
    db.commit()
    return relation_body(db, relation)


def decline_invitation(db, professional, invitation_id):
    sweep(db)
    row = addressed_invitation(db, professional, invitation_id)
    if row.email != professional.email.lower():
        raise ApiError(404, 'not_found')
    if row.status != 'pending':
        db.commit()
        raise ApiError(410, 'invitation_unavailable')
    row.status, row.resolved_at, row.professional_id = 'declined', clock.now(), professional.id
    record_event(db, row.member_id, 'invitation_declined', professional.display_name, professional.id)
    db.commit()
    return invitation_body(row)


def addressed_invitations(db, professional):
    sweep(db); db.commit()
    rows = db.scalars(select(ProInvitation).where(ProInvitation.email == professional.email.lower())
                      .order_by(ProInvitation.created_at.desc(), ProInvitation.id.desc()))
    items = []
    for r in rows:
        body = invitation_body(r)
        body.pop('email')
        body['member_name'] = db.get(Member, r.member_id).display_name or NO_NAME
        items.append(body)
    return {'items': items}


def change_scopes(db, member, relation_id, scopes):
    parsed = rules.parse_scopes(scopes)
    key = parse_id(relation_id)
    relation = db.get(ProRelation, key) if key else None
    if relation is None or relation.member_id != member.id:
        raise ApiError(404, 'not_found')
    if parsed is None:
        raise ApiError(422, 'invalid_scopes')
    if relation.status != 'active':
        raise ApiError(409, 'relation_ended')
    current = grants_of(db, relation)
    if current != parsed:
        for grant in db.scalars(select(ProGrant).where(ProGrant.relation_id == relation.id)):
            if grant.scope not in parsed:
                db.delete(grant)
        for scope in parsed:
            if scope not in current:
                db.add(ProGrant(relation_id=relation.id, scope=scope))
        changed = sorted(set(current) ^ set(parsed))
        pro = db.get(Member, relation.professional_id)
        record_event(db, member.id, 'grants_changed', pro.display_name, pro.id, ','.join(changed))
        db.commit()
    return relation_body(db, relation)


def end_relation(db, relation, by):
    if relation.status != 'active':
        raise ApiError(409, 'relation_ended')
    relation.status, relation.ended_at, relation.ended_by = 'ended', clock.now(), by
    pro = db.get(Member, relation.professional_id)
    record_event(db, relation.member_id, 'relation_ended', pro.display_name, pro.id)
    db.commit()


def member_ends(db, member, relation_id):
    key = parse_id(relation_id)
    relation = db.get(ProRelation, key) if key else None
    if relation is None or relation.member_id != member.id:
        raise ApiError(404, 'not_found')
    end_relation(db, relation, 'member')
    return relation_body(db, relation)


# Professional side

def client_body(db, relation):
    member = db.get(Member, relation.member_id)
    return {'id': str(member.id), 'name': member.display_name or NO_NAME, 'scopes': grants_of(db, relation),
            'status': relation.status, 'started_at': iso(relation.started_at), 'ended_at': iso(relation.ended_at)}


def list_clients(db, professional, status, q):
    if status not in ('active', 'ended'):
        raise ApiError(422, 'invalid_request')
    rows = db.scalars(select(ProRelation).where(
        ProRelation.professional_id == professional.id, ProRelation.status == status)
        .order_by(ProRelation.started_at.desc(), ProRelation.id.desc()))
    needle = (q or '').strip().lower()
    items = [client_body(db, r) for r in rows]
    if needle:
        items = [c for c in items if needle in c['name'].lower()]
    return {'items': items, 'active_count': active_count(db, professional), 'limit': rules.CLIENT_LIMIT}


def authorize_client(db, professional, client_id, scope=None):
    """Evaluate the current relation and grants on this request; never a cached claim."""
    key = parse_id(client_id)
    relation = db.scalar(select(ProRelation).where(
        ProRelation.professional_id == professional.id, ProRelation.member_id == key,
        ProRelation.status == 'active')) if key else None
    if relation is None:
        raise ApiError(404, 'not_found')
    if scope is not None and scope not in grants_of(db, relation):
        raise ApiError(403, 'scope_not_granted')
    return relation


def professional_ends(db, professional, client_id):
    relation = authorize_client(db, professional, client_id)
    end_relation(db, relation, 'professional')
    return client_body(db, relation)
