import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.deps import current_professional
from app.config import settings
from app.db import get_db
from app.main import app
from app.models import Member, ProAuditEvent, ProGrant, ProInvitation, ProRelation
from app.pro import service
from app.pro.professional import require_scope
from app.security.passwords import hash_password
from tests.test_auth_session import login
from tests.test_com import member as make_member
from tests.test_rtn import headers

INVITATIONS = '/api/collaboration/invitations'
RELATIONS = '/api/collaboration/relations'
AUDIT = '/api/collaboration/audit'
CLIENTS = '/api/pro/clients'
NOT_FOUND = {'error': {'code': 'not_found'}}


@pytest.fixture
def flag(monkeypatch):
    monkeypatch.setattr(settings, 'professional_enabled', True)


@pytest.fixture
def pinned(monkeypatch):
    """Invitation tokens are tok-1, tok-2 and so on, in creation order."""
    counter = iter(range(1, 1000))
    monkeypatch.setattr(service, 'new_token', lambda: f'tok-{next(counter)}')


def professional(client_factory, engine, email='coach@example.com', name='Coach', specialty='trainer'):
    with Session(engine) as db:
        db.add(Member(email=email, password_hash=hash_password('long password'), email_verified_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                      display_name=name, account_type='professional', specialty=specialty))
        db.commit()
    client = client_factory()
    assert login(client, email=email).status_code == 200
    return client


def post(client, url, **body):
    return client.post(url, json=body, headers=headers(client))


def invite(client, email='coach@example.com', scopes=('training', 'progress')):
    return post(client, INVITATIONS, email=email, scopes=list(scopes))


def rows(engine, model):
    with Session(engine) as db:
        return list(db.scalars(select(model)))


def count(engine, model):
    with Session(engine) as db:
        return db.scalar(select(func.count()).select_from(model))


def accept(pro, invitation_id, **body):
    return pro.post(f'/api/pro/invitations/{invitation_id}/accept', json=body, headers=headers(pro))


def active_relation(client_factory, engine, outbox, member_email='ana@example.com', pro_email='coach@example.com',
                    scopes=('training', 'progress'), name='Ana Ruiz', pro=None):
    """A member, a professional and an accepted invitation. Returns (member client, professional client, relation body)."""
    ana = make_member(client_factory, outbox, member_email, name)
    pro = pro or professional(client_factory, engine, pro_email)
    created = invite(ana, pro_email, scopes)
    assert created.status_code == 201, created.text
    accepted = accept(pro, created.json()['id'])
    assert accepted.status_code == 200, accepted.text
    return ana, pro, accepted.json()


def member_id(engine, email):
    with Session(engine) as db:
        return str(db.scalar(select(Member.id).where(Member.email == email)))


def kinds(engine):
    return [e.kind for e in sorted(rows(engine, ProAuditEvent), key=lambda e: e.id)]


def test_every_professional_route_is_a_safe_not_found_while_the_flag_is_off(client_factory, engine, outbox):
    assert settings.professional_enabled is False
    ana = make_member(client_factory, outbox, 'ana@example.com', 'Ana')
    pro = professional(client_factory, engine)
    anonymous = client_factory()
    some = str(uuid.uuid4())
    calls = [
        ('post', INVITATIONS, {'email': 'x@example.com', 'scopes': ['training']}),
        ('get', INVITATIONS, None),
        ('post', f'{INVITATIONS}/{some}/revoke', None),
        ('get', RELATIONS, None),
        ('put', f'{RELATIONS}/{some}/scopes', {'scopes': ['training']}),
        ('post', f'{RELATIONS}/{some}/revoke', None),
        ('get', AUDIT, None),
        ('get', '/api/pro/invitations/by-token/anything', None),
        ('post', '/api/pro/signup', {'token': 'tok', 'name': 'N', 'password': 'long password', 'specialty': 'trainer'}),
        ('post', f'/api/pro/invitations/{some}/accept', {}),
        ('post', f'/api/pro/invitations/{some}/decline', None),
        ('get', '/api/pro/invitations', None),
        ('get', '/api/pro/me', None),
        ('get', CLIENTS, None),
        ('get', f'{CLIENTS}/{some}/summary', None),
        ('post', f'{CLIENTS}/{some}/end', None),
    ]
    for who in (ana, pro, anonymous):
        for method, url, body in calls:
            kwargs = {'headers': headers(who)} if who is not anonymous else {'headers': {}}
            if body is not None:
                kwargs['json'] = body
            result = getattr(who, method)(url, **kwargs)
            assert result.status_code == 404 and result.json() == NOT_FOUND, (method, url, result.status_code, result.text)
    assert count(engine, ProInvitation) == count(engine, ProRelation) == count(engine, ProAuditEvent) == 0
    assert count(engine, Member) == 2


def test_a_professional_session_is_not_a_member_session(client_factory, engine, outbox, flag):
    pro = professional(client_factory, engine)
    assert pro.get('/api/auth/me').status_code == 403 and pro.get('/api/auth/me').json()['error']['code'] == 'not_a_member'
    assert pro.get(INVITATIONS).json()['error']['code'] == 'not_a_member'
    assert pro.get('/api/me/profile').status_code == 403
    assert pro.get('/api/pro/me').json() == {'name': 'Coach', 'email': 'coach@example.com', 'specialty': 'trainer'}


def test_the_member_invites_a_professional_with_scopes(client_factory, engine, outbox, flag, fake_clock):
    ana = make_member(client_factory, outbox, 'ana@example.com', 'Ana')
    result = invite(ana, 'ana.coach@example.com', ('training', 'progress'))
    assert result.status_code == 201, result.text
    body = result.json()
    assert body['status'] == 'pending' and body['email'] == 'ana.coach@example.com'
    assert body['scopes'] == ['training', 'progress']
    created = datetime.fromisoformat(body['created_at'].replace('Z', '+00:00'))
    assert datetime.fromisoformat(body['expires_at'].replace('Z', '+00:00')) == created + timedelta(days=7)
    listed = ana.get(INVITATIONS).json()['items']
    assert [i['id'] for i in listed] == [body['id']]
    assert 'token' not in body and 'token_hash' not in body




def test_an_invitation_with_no_valid_scope_or_email_is_rejected(client_factory, engine, outbox, flag):
    ana = make_member(client_factory, outbox, 'ana@example.com', 'Ana')
    cases = [
        ({'email': 'c@example.com', 'scopes': []}, 'scopes'),
        ({'email': 'c@example.com', 'scopes': ['recipes']}, 'scopes'),
        ({'email': 'c@example.com', 'scopes': ['training', 'recipes']}, 'scopes'),
        ({'email': 'c@example.com'}, 'scopes'),
        ({'email': 'not-an-email', 'scopes': ['training']}, 'email'),
        ({'email': 'ana@example.com', 'scopes': ['training']}, 'email'),
    ]
    for body, field in cases:
        result = ana.post(INVITATIONS, json=body, headers=headers(ana))
        assert result.status_code == 422, (body, result.text)
        assert result.json() == {'error': {'code': 'invalid_invitation', 'field': field}}, body
    assert count(engine, ProInvitation) == 0 and count(engine, ProAuditEvent) == 0


def test_a_second_pending_invitation_to_the_same_email_is_refused(client_factory, engine, outbox, flag):
    ana = make_member(client_factory, outbox, 'ana@example.com', 'Ana')
    first = invite(ana, 'coach@example.com', ('training',))
    assert first.status_code == 201
    again = invite(ana, 'Coach@Example.com', ('nutrition',))
    assert again.status_code == 409 and again.json()['error']['code'] == 'invitation_pending'
    stored = rows(engine, ProInvitation)
    assert len(stored) == 1 and stored[0].scopes == ['training'] and stored[0].status == 'pending'
    assert ana.get(INVITATIONS).json()['items'] == [first.json()]


def test_a_pending_invitation_is_revoked_by_the_member(client_factory, engine, outbox, flag):
    ana = make_member(client_factory, outbox, 'ana@example.com', 'Ana')
    pro = professional(client_factory, engine)
    created = invite(ana).json()
    revoked = post(ana, f"{INVITATIONS}/{created['id']}/revoke")
    assert revoked.status_code == 200 and revoked.json()['status'] == 'revoked'
    result = accept(pro, created['id'])
    assert result.status_code == 410 and result.json()['error']['code'] == 'invitation_unavailable'
    assert count(engine, ProRelation) == 0
    assert kinds(engine) == ['invitation_created', 'invitation_revoked']
    assert post(ana, f"{INVITATIONS}/{created['id']}/revoke").status_code == 410
    assert post(ana, f'{INVITATIONS}/{uuid.uuid4()}/revoke').status_code == 404


def test_an_invitation_is_unavailable_after_7_days(client_factory, engine, outbox, flag, fake_clock):
    fake_clock.value = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    ana = make_member(client_factory, outbox, 'ana@example.com', 'Ana')
    pro = professional(client_factory, engine)
    created = invite(ana).json()
    late = invite(ana, 'other@example.com').json()
    fake_clock.value = datetime(2026, 1, 8, 9, 59, tzinfo=timezone.utc)
    assert ana.get(INVITATIONS).json()['items'][0]['status'] == 'pending'
    accepted = accept(pro, late['id'], link_account=True)
    assert accepted.status_code == 200
    fake_clock.value = datetime(2026, 1, 8, 10, 1, tzinfo=timezone.utc)
    result = accept(pro, created['id'])
    assert result.status_code == 410 and result.json()['error']['code'] == 'invitation_unavailable'
    assert [i['status'] for i in ana.get(INVITATIONS).json()['items'] if i['id'] == created['id']] == ['expired']
    assert [r.status for r in rows(engine, ProRelation)] == ['active']
    assert 'invitation_expired' in kinds(engine)
    assert kinds(engine).count('invitation_expired') == 1


def test_a_professional_account_is_created_from_an_invitation_link(client_factory, engine, outbox, flag, pinned):
    ana = make_member(client_factory, outbox, 'ana@example.com', 'Ana')
    created = invite(ana, 'coach@example.com', ('training', 'progress')).json()
    visitor = client_factory()
    seen = visitor.get('/api/pro/invitations/by-token/tok-1')
    assert seen.status_code == 200
    assert seen.json() == {'id': created['id'], 'status': 'pending', 'member_name': 'Ana', 'scopes': ['training', 'progress'],
                           'expires_at': created['expires_at'], 'invited_email': 'coach@example.com', 'account_exists': False}
    result = visitor.post('/api/pro/signup', json={'token': 'tok-1', 'name': 'Ana Coach', 'password': 'long password', 'specialty': 'trainer'})
    assert result.status_code == 201, result.text
    assert result.json() == {'professional': {'name': 'Ana Coach', 'email': 'coach@example.com', 'specialty': 'trainer', 'email_verified': True}}
    with Session(engine) as db:
        account = db.scalar(select(Member).where(Member.email == 'coach@example.com'))
        assert account.account_type == 'professional' and account.email_verified_at is not None and account.specialty == 'trainer'
        assert db.scalar(select(ProInvitation.status)) == 'pending'
        assert db.scalar(select(func.count()).select_from(ProRelation)) == 0
    assert visitor.get('/api/pro/me').json()['email'] == 'coach@example.com'
    assert login(client_factory(), email='coach@example.com').status_code == 200
    again = client_factory().post('/api/pro/signup', json={'token': 'tok-1', 'name': 'X', 'password': 'long password', 'specialty': 'trainer'})
    assert again.status_code == 404
    bad = invite(ana, 'new@example.com').json()
    for payload, code in (({'specialty': 'coach'}, 'invalid_specialty'), ({'password': 'short'}, 'invalid_request'), ({'name': ' '}, 'invalid_request')):
        body = {'token': 'tok-2', 'name': 'N', 'password': 'long password', 'specialty': 'trainer', **payload}
        result = client_factory().post('/api/pro/signup', json=body)
        assert result.status_code == 422 and result.json()['error']['code'] == code, payload
    assert bad['status'] == 'pending' and count(engine, Member) == 2


def test_there_is_no_independent_professional_registration(client_factory, engine, outbox, flag, pinned):
    ana = make_member(client_factory, outbox, 'ana@example.com', 'Ana')
    created = invite(ana).json()
    post(ana, f"{INVITATIONS}/{created['id']}/revoke")
    anonymous = client_factory()
    base = {'name': 'Coach', 'password': 'long password', 'specialty': 'trainer'}
    for body in ({**base}, {**base, 'token': ''}, {**base, 'token': 'unknown'}, {**base, 'token': 'tok-1'}):
        result = anonymous.post('/api/pro/signup', json=body)
        assert result.status_code == 404 and result.json() == NOT_FOUND, body
    assert anonymous.get('/api/pro/invitations/by-token/unknown').status_code == 404
    assert count(engine, Member) == 1


def test_a_member_account_cannot_accept_an_invitation(client_factory, engine, outbox, flag):
    ana = make_member(client_factory, outbox, 'ana@example.com', 'Ana')
    bob = make_member(client_factory, outbox, 'bob@example.com', 'Bob')
    created = invite(ana, 'bob@example.com').json()
    result = accept(bob, created['id'])
    assert result.status_code == 403 and result.json()['error']['code'] == 'not_a_professional'
    assert rows(engine, ProInvitation)[0].status == 'pending' and count(engine, ProRelation) == 0
    assert client_factory().post(f"/api/pro/invitations/{created['id']}/accept", json={}).status_code == 401


def test_accepting_creates_an_active_relation_with_the_invited_grants(client_factory, engine, outbox, flag):
    ana, pro, relation = active_relation(client_factory, engine, outbox)
    assert relation['status'] == 'active' and relation['scopes'] == ['training', 'progress']
    assert relation['professional'] == {'name': 'Coach', 'specialty': 'trainer'}
    assert relation['ended_at'] is None and relation['ended_by'] is None
    assert ana.get(INVITATIONS).json()['items'][0]['status'] == 'accepted'
    assert ana.get(RELATIONS).json()['items'] == [relation]
    with Session(engine) as db:
        assert sorted(g.scope for g in db.scalars(select(ProGrant))) == ['progress', 'training']
    clients = pro.get(CLIENTS).json()
    assert [c['name'] for c in clients['items']] == ['Ana Ruiz'] and clients['active_count'] == 1 and clients['limit'] == 20
    assert 'email' not in clients['items'][0]
    assert accept(pro, rows(engine, ProInvitation)[0].id).status_code == 410


def test_a_different_email_needs_an_explicit_account_link(client_factory, engine, outbox, flag):
    ana = make_member(client_factory, outbox, 'ana@example.com', 'Ana')
    pro = professional(client_factory, engine, 'other@example.com', 'Other')
    created = invite(ana, 'coach@example.com').json()
    first = accept(pro, created['id'])
    assert first.status_code == 409 and first.json()['error']['code'] == 'email_mismatch'
    assert count(engine, ProRelation) == 0 and 'account_linked' not in kinds(engine)
    refused = accept(pro, created['id'], link_account=False)
    assert refused.status_code == 409
    second = accept(pro, created['id'], link_account=True)
    assert second.status_code == 200 and second.json()['status'] == 'active'
    assert kinds(engine) == ['invitation_created', 'account_linked', 'invitation_accepted']
    events = ana.get(AUDIT).json()['items']
    assert [e['kind'] for e in events][:2] == ['invitation_accepted', 'account_linked']


def test_a_professional_declines_an_invitation(client_factory, engine, outbox, flag):
    ana = make_member(client_factory, outbox, 'ana@example.com', 'Ana')
    pro = professional(client_factory, engine)
    created = invite(ana).json()
    listed = pro.get('/api/pro/invitations').json()['items']
    assert [(i['id'], i['member_name'], i['status']) for i in listed] == [(created['id'], 'Ana', 'pending')]
    assert 'email' not in listed[0]
    declined = post(pro, f"/api/pro/invitations/{created['id']}/decline")
    assert declined.status_code == 200 and declined.json()['status'] == 'declined'
    assert count(engine, ProRelation) == 0
    assert ana.get(INVITATIONS).json()['items'][0]['status'] == 'declined'
    assert post(pro, f"/api/pro/invitations/{created['id']}/decline").status_code == 410
    assert kinds(engine) == ['invitation_created', 'invitation_declined']


def test_the_cap_of_20_active_clients_is_checked_at_acceptance(client_factory, engine, outbox, flag):
    pro = professional(client_factory, engine)
    ana = make_member(client_factory, outbox, 'ana@example.com', 'Ana')
    relations = []
    for n in range(20):
        _, _, relation = active_relation(client_factory, engine, outbox, f'm{n}@example.com', pro=pro, name=f'Cliente {n}')
        relations.append(member_id(engine, f'm{n}@example.com'))
    assert pro.get(CLIENTS).json()['active_count'] == 20
    pending = invite(ana).json()
    blocked = accept(pro, pending['id'])
    assert blocked.status_code == 409 and blocked.json()['error']['code'] == 'client_limit'
    assert ana.get(INVITATIONS).json()['items'][0]['status'] == 'pending'
    assert post(pro, f'{CLIENTS}/{relations[0]}/end').status_code == 200
    ok = accept(pro, pending['id'])
    assert ok.status_code == 200
    assert pro.get(CLIENTS).json()['active_count'] == 20


def test_the_member_changes_the_scopes_of_an_active_relation(client_factory, engine, outbox, flag):
    ana, pro, relation = active_relation(client_factory, engine, outbox)
    url = f"{RELATIONS}/{relation['id']}/scopes"
    changed = ana.put(url, json={'scopes': ['nutrition', 'progress']}, headers=headers(ana))
    assert changed.status_code == 200 and changed.json()['scopes'] == ['nutrition', 'progress']
    with Session(engine) as db:
        assert sorted(g.scope for g in db.scalars(select(ProGrant))) == ['nutrition', 'progress']
    events = [e for e in rows(engine, ProAuditEvent) if e.kind == 'grants_changed']
    assert len(events) == 1 and events[0].scope == 'nutrition,training' and events[0].professional_name == 'Coach'
    same = ana.put(url, json={'scopes': ['progress', 'nutrition']}, headers=headers(ana))
    assert same.status_code == 200 and kinds(engine).count('grants_changed') == 1
    for scopes in ([], ['recipes'], None):
        bad = ana.put(url, json={'scopes': scopes}, headers=headers(ana))
        assert bad.status_code == 422 and bad.json()['error']['code'] == 'invalid_scopes'
    assert ana.put(f'{RELATIONS}/{uuid.uuid4()}/scopes', json={'scopes': ['training']}, headers=headers(ana)).status_code == 404
    assert pro.get(CLIENTS).json()['items'][0]['scopes'] == ['nutrition', 'progress']


def test_the_member_ends_the_relation(client_factory, engine, outbox, flag):
    ana, pro, relation = active_relation(client_factory, engine, outbox)
    ended = post(ana, f"{RELATIONS}/{relation['id']}/revoke")
    assert ended.status_code == 200 and ended.json()['status'] == 'ended' and ended.json()['ended_by'] == 'member'
    assert ended.json()['ended_at'] is not None
    listed = pro.get(f'{CLIENTS}?status=ended').json()['items']
    assert [(c['name'], c['status']) for c in listed] == [('Ana Ruiz', 'ended')]
    assert pro.get(CLIENTS).json()['items'] == [] and pro.get(CLIENTS).json()['active_count'] == 0
    assert kinds(engine).count('relation_ended') == 1
    assert post(ana, f"{RELATIONS}/{relation['id']}/revoke").status_code == 409
    assert ana.put(f"{RELATIONS}/{relation['id']}/scopes", json={'scopes': ['training']}, headers=headers(ana)).json()['error']['code'] == 'relation_ended'
    again = invite(ana)
    assert again.status_code == 201
    renewed = accept(pro, again.json()['id'])
    assert renewed.status_code == 200 and renewed.json()['id'] != relation['id']
    assert pro.get(f'{CLIENTS}?status=bad').status_code == 422


def test_the_professional_ends_the_relation(client_factory, engine, outbox, flag):
    ana, pro, relation = active_relation(client_factory, engine, outbox)
    client = member_id(engine, 'ana@example.com')
    ended = post(pro, f'{CLIENTS}/{client}/end')
    assert ended.status_code == 200 and ended.json()['status'] == 'ended' and ended.json()['name'] == 'Ana Ruiz'
    seen = ana.get(RELATIONS).json()['items'][0]
    assert seen['status'] == 'ended' and seen['ended_by'] == 'professional'
    assert kinds(engine).count('relation_ended') == 1
    assert post(pro, f'{CLIENTS}/{client}/end').status_code == 404


def test_revoking_denies_the_next_request_at_once(client_factory, engine, outbox, flag):
    ana, pro, relation = active_relation(client_factory, engine, outbox)
    client = member_id(engine, 'ana@example.com')
    first = pro.get(f'{CLIENTS}/{client}/summary')
    assert first.status_code == 200 and first.json() == {'client': {'id': client, 'name': 'Ana Ruiz'}, 'scopes': ['training', 'progress']}
    assert post(ana, f"{RELATIONS}/{relation['id']}/revoke").status_code == 200
    second = pro.get(f'{CLIENTS}/{client}/summary')
    assert second.status_code == 404 and second.json() == NOT_FOUND
    assert pro.get('/api/pro/me').status_code == 200
    bob = make_member(client_factory, outbox, 'bob@example.com', 'Bob')
    stranger = pro.get(f"{CLIENTS}/{member_id(engine, 'bob@example.com')}/summary")
    missing = pro.get(f'{CLIENTS}/{uuid.uuid4()}/summary')
    garbage = pro.get(f'{CLIENTS}/not-an-id/summary')
    assert stranger.json() == missing.json() == garbage.json() == NOT_FOUND
    assert stranger.status_code == missing.status_code == garbage.status_code == 404
    assert client_factory().get(f'{CLIENTS}/{client}/summary').status_code == 401
    assert bob.get(f'{CLIENTS}/{client}/summary').json()['error']['code'] == 'not_a_professional'


@pytest.fixture
def probe():
    router = APIRouter()
    for scope in ('training', 'progress'):
        router.add_api_route(f'/api/pro/_probe/{{client_id}}/{scope}', lambda: {'ok': True}, methods=['GET'],
                             dependencies=[Depends(require_scope(scope))])
    before = len(app.router.routes)
    app.include_router(router)
    yield
    del app.router.routes[before:]


def test_removing_a_scope_denies_that_scope_at_once(client_factory, engine, outbox, flag, probe):
    ana, pro, relation = active_relation(client_factory, engine, outbox)
    client = member_id(engine, 'ana@example.com')
    for scope in ('training', 'progress'):
        assert pro.get(f'/api/pro/_probe/{client}/{scope}').status_code == 200
    changed = ana.put(f"{RELATIONS}/{relation['id']}/scopes", json={'scopes': ['training']}, headers=headers(ana))
    assert changed.status_code == 200
    assert pro.get(f'/api/pro/_probe/{client}/training').status_code == 200
    denied = pro.get(f'/api/pro/_probe/{client}/progress')
    assert denied.status_code == 403 and denied.json() == {'error': {'code': 'scope_not_granted'}}
    assert pro.get(f'{CLIENTS}/{client}/summary').json()['scopes'] == ['training']


def test_the_member_lists_their_audit_events(client_factory, engine, outbox, flag, fake_clock):
    ana = make_member(client_factory, outbox, 'ana@example.com', 'Ana')
    bob = make_member(client_factory, outbox, 'bob@example.com', 'Bob')
    pro = professional(client_factory, engine, 'coach@example.com', 'Coach')
    created = invite(ana, 'coach@example.com', ('training', 'progress')).json()
    fake_clock.advance(timedelta(minutes=1))
    relation = accept(pro, created['id']).json()
    fake_clock.advance(timedelta(minutes=1))
    assert ana.put(f"{RELATIONS}/{relation['id']}/scopes", json={'scopes': ['training']}, headers=headers(ana)).status_code == 200
    fake_clock.advance(timedelta(minutes=1))
    with Session(engine) as db:
        ana_id = db.scalar(select(Member.id).where(Member.email == 'ana@example.com'))
        pro_id = db.scalar(select(Member.id).where(Member.email == 'coach@example.com'))
        service.record_event(db, ana_id, 'read', 'Coach', pro_id, 'training')
        db.commit()
        fake_clock.advance(timedelta(minutes=1))
        service.record_event(db, ana_id, 'read', 'Coach', pro_id, 'training')
        db.commit()
    invite(bob, 'coach@example.com', ('nutrition',))
    listed = ana.get(AUDIT)
    assert listed.status_code == 200
    body = listed.json()
    assert body['next'] is None
    assert [e['kind'] for e in body['items']] == ['read', 'read', 'grants_changed', 'invitation_accepted', 'invitation_created']
    assert all(e['professional'] == {'name': 'Coach'} for e in body['items'])
    assert [e['scope'] for e in body['items']] == ['training', 'training', 'progress', None, None]
    assert body['items'][0]['at'] > body['items'][-1]['at']
    for event in body['items']:
        assert set(event) == {'id', 'at', 'kind', 'professional', 'scope'}
    assert [e['kind'] for e in bob.get(AUDIT).json()['items']] == ['invitation_created']
    assert pro.get(AUDIT).json()['error']['code'] == 'not_a_member'
    with Session(engine) as db:
        for _ in range(52):
            service.record_event(db, ana_id, 'read', 'Coach', pro_id, 'training')
        db.commit()
    first = ana.get(AUDIT).json()
    assert len(first['items']) == 50 and first['next'] == '50'
    rest = ana.get(f"{AUDIT}?cursor={first['next']}").json()
    assert len(rest['items']) == 7 and rest['next'] is None
    assert ana.get(f'{AUDIT}?cursor=x').status_code == 422
