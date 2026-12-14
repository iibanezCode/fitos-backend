import re
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Member, ProAuditEvent, ProGrant, ProInvitation, ProRelation
from app.pro import service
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
        ('get', f'{CLIENTS}/{some}/training', None),
        ('get', f'{CLIENTS}/{some}/nutrition', None),
        ('get', f'{CLIENTS}/{some}/progress', None),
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
    assert first.status_code == 200 and first.json()['client'] == {'id': client, 'name': 'Ana Ruiz'}
    assert first.json()['scopes'] == ['training', 'progress']
    assert pro.get(f'{CLIENTS}/{client}/training').status_code == 200
    assert post(ana, f"{RELATIONS}/{relation['id']}/revoke").status_code == 200
    reads = count(engine, ProAuditEvent)
    for path in ('summary', 'training', 'progress', 'nutrition'):
        second = pro.get(f'{CLIENTS}/{client}/{path}')
        assert second.status_code == 404 and second.json() == NOT_FOUND, path
    assert count(engine, ProAuditEvent) == reads
    assert pro.get('/api/pro/me').status_code == 200
    bob = make_member(client_factory, outbox, 'bob@example.com', 'Bob')
    stranger = pro.get(f"{CLIENTS}/{member_id(engine, 'bob@example.com')}/summary")
    missing = pro.get(f'{CLIENTS}/{uuid.uuid4()}/summary')
    garbage = pro.get(f'{CLIENTS}/not-an-id/summary')
    assert stranger.json() == missing.json() == garbage.json() == NOT_FOUND
    assert stranger.status_code == missing.status_code == garbage.status_code == 404
    assert client_factory().get(f'{CLIENTS}/{client}/summary').status_code == 401
    assert bob.get(f'{CLIENTS}/{client}/summary').json()['error']['code'] == 'not_a_professional'


def test_removing_a_scope_denies_that_scope_at_once(client_factory, engine, outbox, flag):
    ana, pro, relation = active_relation(client_factory, engine, outbox)
    client = member_id(engine, 'ana@example.com')
    for scope in ('training', 'progress'):
        assert pro.get(f'{CLIENTS}/{client}/{scope}').status_code == 200
    changed = ana.put(f"{RELATIONS}/{relation['id']}/scopes", json={'scopes': ['training']}, headers=headers(ana))
    assert changed.status_code == 200
    assert pro.get(f'{CLIENTS}/{client}/training').status_code == 200
    denied = pro.get(f'{CLIENTS}/{client}/progress')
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


# Professional reads per scope (T02)

SECRETS = ('Receta secreta', 'Nota privada de rutina', 'Nota privada de serie', 'Nota privada de cardio',
           'Nota privada de peso', 'ana_fit', 'Bio publica', 'ana@example.com')


def seed_client(engine, email='ana@example.com'):
    """A client with a strength session, a cardio session, two routines, nutrition, a target, measurements and private data."""
    from datetime import date
    from decimal import Decimal
    from app.models import (BodyMeasurement, CommunityProfile, Exercise, NutritionEntry, NutritionMeal, NutritionRecipe,
                            NutritionTarget, Routine, RoutineExercise, WorkoutCardioEntry, WorkoutSession,
                            WorkoutSessionExercise, WorkoutSessionSet)
    from app.catalog.seed import load
    start = datetime(2025, 12, 30, 10, 0, tzinfo=timezone.utc)
    with Session(engine) as db:
        load(db)
        db.flush()
        mid = db.scalar(select(Member.id).where(Member.email == email))
        strength = db.scalars(select(Exercise).where(Exercise.kind == 'strength', Exercise.member_id.is_(None))).first()
        cardio = db.scalars(select(Exercise).where(Exercise.kind == 'cardio', Exercise.member_id.is_(None))).first()
        routine = Routine(member_id=mid, name='Fuerza A', notes='Nota privada de rutina')
        other = Routine(member_id=mid, name='Cardio B', kind='cardio', notes='Nota privada de rutina')
        db.add_all([routine, other])
        db.flush()
        db.add(RoutineExercise(routine_id=routine.id, position=0, exercise_id=strength.id, target_sets=3, target_reps=8,
                               notes='Nota privada de rutina'))
        db.add(RoutineExercise(routine_id=other.id, position=0, exercise_id=cardio.id, target_duration_s=1800))
        first = WorkoutSession(member_id=mid, routine_id=routine.id, routine_name='Fuerza A', started_at=start,
                               finished_at=start + timedelta(minutes=45))
        second = WorkoutSession(member_id=mid, routine_name='Carrera', kind='cardio', started_at=start + timedelta(days=1),
                                finished_at=start + timedelta(days=1, minutes=30))
        db.add_all([first, second])
        db.flush()
        row = WorkoutSessionExercise(session_id=first.id, position=0, exercise_id=strength.id, notes='Nota privada de serie')
        db.add(row)
        db.flush()
        for position, (weight, reps) in enumerate(((60, 8), (62.5, 6))):
            db.add(WorkoutSessionSet(session_exercise_id=row.id, position=position, weight_kg=Decimal(str(weight)),
                                     reps=reps, completed=True))
        db.add(WorkoutCardioEntry(session_id=second.id, position=0, exercise_id=cardio.id, duration_s=1800,
                                  distance_km=Decimal('5.00'), avg_hr=150, notes='Nota privada de cardio'))
        meal = NutritionMeal(member_id=mid, name='Comida', position=0)
        db.add(meal)
        db.flush()
        recipe = NutritionRecipe(member_id=mid, name='Receta secreta', servings=Decimal(2))
        db.add(recipe)
        db.flush()
        for day, kcal in ((date(2025, 12, 31), 500), (date(2025, 12, 31), 300), (date(2026, 1, 1), 700)):
            db.add(NutritionEntry(member_id=mid, meal_id=meal.id, recipe_id=recipe.id, date=day, source='recipe',
                                  name='Receta secreta', unit='g', quantity=100, kcal=kcal, protein=30, carbs=40, fat=10))
        db.add(NutritionTarget(member_id=mid, kcal=2200, protein=150, carbs=250, fat=70, effective_from=date(2025, 12, 1)))
        for day, weight, waist in ((date(2025, 12, 20), '82.0', '90.0'), (date(2025, 12, 31), '81.2', None)):
            db.add(BodyMeasurement(member_id=mid, date=day, weight_kg=Decimal(weight),
                                   waist_cm=None if waist is None else Decimal(waist), note='Nota privada de peso'))
        db.add(CommunityProfile(member_id=mid, pseudonym='ana-pseudo', handle='ana_fit', bio='Bio publica',
                                vis_bio='public', vis_display_name='public'))
        db.commit()
    return mid


def scoped(client_factory, engine, outbox, scopes, **extra):
    ana, pro, relation = active_relation(client_factory, engine, outbox, scopes=scopes, **extra)
    return ana, pro, relation, member_id(engine, extra.get('member_email', 'ana@example.com'))


def reads(engine):
    return [e for e in rows(engine, ProAuditEvent) if e.kind == 'read']


def test_the_client_summary_shows_only_the_granted_scopes(client_factory, engine, outbox, flag):
    ana, pro, relation, client = scoped(client_factory, engine, outbox, ('training', 'progress'))
    seed_client(engine)
    result = pro.get(f'{CLIENTS}/{client}/summary')
    assert result.status_code == 200, result.text
    body = result.json()
    assert set(body) == {'client', 'scopes', 'training', 'progress'}
    assert body['client'] == {'id': client, 'name': 'Ana Ruiz'} and body['scopes'] == ['training', 'progress']
    assert body['training'] == {'last_session_at': '2025-12-31T10:00:00Z', 'sessions_last_30_days': 2}
    assert body['progress']['latest_weight'] == 81.2 and body['progress']['latest_waist'] == 90.0
    assert isinstance(body['progress']['streak_weeks'], int)
    assert 'nutrition' not in body
    assert reads(engine) == []


def test_the_training_scope_returns_sessions_routines_and_volume(client_factory, engine, outbox, flag):
    ana, pro, relation, client = scoped(client_factory, engine, outbox, ('training',))
    seed_client(engine)
    result = pro.get(f'{CLIENTS}/{client}/training')
    assert result.status_code == 200, result.text
    body = result.json()
    assert set(body) == {'sessions', 'routines', 'weekly_volume'}
    cardio, strength = body['sessions']
    assert (cardio['kind'], strength['kind']) == ('cardio', 'strength')
    assert strength['routine_name'] == 'Fuerza A' and strength['sets'] == 2 and strength['volume_kg'] == 855.0
    assert [s['weight_kg'] for s in strength['exercises'][0]['sets']] == [60.0, 62.5]
    assert [s['reps'] for s in strength['exercises'][0]['sets']] == [8, 6]
    assert cardio['distance_km'] == 5.0 and cardio['duration_s'] == 1800
    assert cardio['entries'][0]['avg_hr'] == 150 and cardio['entries'][0]['pace_s_per_km'] == 360
    assert [r['name'] for r in body['routines']] == ['Fuerza A', 'Cardio B']
    assert body['routines'][0]['exercises'][0]['target_sets'] == 3
    assert sum(w['volume_kg'] for w in body['weekly_volume']) == 855.0
    assert sum(w['sessions'] for w in body['weekly_volume']) == 1
    events = reads(engine)
    assert len(events) == 1 and events[0].scope == 'training' and str(events[0].member_id) == client


def test_the_nutrition_and_progress_scopes_return_only_their_data(client_factory, engine, outbox, flag):
    ana, pro, relation, client = scoped(client_factory, engine, outbox, ('nutrition', 'progress'))
    seed_client(engine)
    nutrition = pro.get(f'{CLIENTS}/{client}/nutrition')
    assert nutrition.status_code == 200, nutrition.text
    body = nutrition.json()
    assert set(body) == {'days', 'target'}
    assert body['days'] == [{'date': '2026-01-01', 'calories': 700.0, 'protein': 30.0, 'carbs': 40.0, 'fat': 10.0},
                            {'date': '2025-12-31', 'calories': 800.0, 'protein': 60.0, 'carbs': 80.0, 'fat': 20.0}]
    assert body['target'] == {'calories': 2200.0, 'protein': 150.0, 'carbs': 250.0, 'fat': 70.0, 'fiber': None}
    progress = pro.get(f'{CLIENTS}/{client}/progress')
    assert progress.status_code == 200, progress.text
    data = progress.json()
    assert set(data) == {'weight_trend', 'waist_trend', 'records', 'streak_weeks'}
    assert data['weight_trend'] == [{'date': '2025-12-20', 'weight_kg': 82.0}, {'date': '2025-12-31', 'weight_kg': 81.2}]
    assert data['waist_trend'] == [{'date': '2025-12-20', 'waist_cm': 90.0}]
    assert data['records']['exercises'][0]['weight_kg'] == 62.5 and data['records']['best_session']['volume_kg'] == 855.0
    assert 'sessions' not in data and 'days' not in data
    assert [e.scope for e in reads(engine)] == ['nutrition', 'progress']


def test_nothing_outside_the_scopes_is_ever_returned(client_factory, engine, outbox, flag):
    ana, pro, relation, client = scoped(client_factory, engine, outbox, ('training', 'nutrition', 'progress'))
    seed_client(engine)
    texts = [pro.get(f'{CLIENTS}/{client}/{path}').text for path in ('summary', 'training', 'nutrition', 'progress')]
    assert all('"' in t and len(t) > 20 for t in texts)
    for text in texts:
        for secret in SECRETS:
            assert secret not in text, secret
        for key in ('"handle"', '"email"', '"notes"', '"bio"', '"recipe', '"profile"'):
            assert key not in text, key
    assert pro.get(f'{CLIENTS}').text.count('ana@example.com') == 0


def test_a_professional_read_is_audited_without_health_values(client_factory, engine, outbox, flag, fake_clock):
    ana, pro, relation, client = scoped(client_factory, engine, outbox, ('training',))
    seed_client(engine)
    fake_clock.advance(timedelta(hours=1))
    assert pro.get(f'{CLIENTS}/{client}/training').status_code == 200
    events = reads(engine)
    assert len(events) == 1
    event = events[0]
    assert (event.kind, event.scope, event.professional_name, str(event.member_id)) == ('read', 'training', 'Coach', client)
    assert event.at.replace(tzinfo=None) == fake_clock.now().replace(tzinfo=None)
    assert {c.name for c in ProAuditEvent.__table__.columns} == {'id', 'member_id', 'professional_id', 'professional_name', 'kind', 'scope', 'at'}
    listed = ana.get(AUDIT).json()['items'][0]
    assert listed['kind'] == 'read' and listed['scope'] == 'training' and listed['professional'] == {'name': 'Coach'}
    assert set(listed) == {'id', 'at', 'kind', 'professional', 'scope'}
    for value in ('855', '60.0', 'Fuerza', '2200'):
        assert value not in str(listed)


def test_the_client_file_shows_tabs_only_for_granted_scopes(client_factory, engine, outbox, flag):
    ana, pro, relation, client = scoped(client_factory, engine, outbox, ('nutrition', 'progress'))
    seed_client(engine)
    summary = pro.get(f'{CLIENTS}/{client}/summary').json()
    assert summary['scopes'] == ['nutrition', 'progress'] and set(summary) == {'client', 'scopes', 'nutrition', 'progress'}
    assert summary['nutrition']['days_logged_last_7'] == 2 and summary['nutrition']['target']['calories'] == 2200.0
    assert pro.get(f'{CLIENTS}/{client}/nutrition').status_code == 200
    assert pro.get(f'{CLIENTS}/{client}/progress').status_code == 200
    denied = pro.get(f'{CLIENTS}/{client}/training')
    assert denied.status_code == 403 and denied.json() == {'error': {'code': 'scope_not_granted'}}
    for scope in ('training', 'nutrition', 'progress'):
        for method in ('post', 'put', 'patch', 'delete'):
            result = getattr(pro, method)(f'{CLIENTS}/{client}/{scope}', headers=headers(pro))
            assert result.status_code in (404, 405), (method, scope)
    assert [e.scope for e in reads(engine)] == ['nutrition', 'progress']


def test_a_scope_that_was_not_granted_is_denied(client_factory, engine, outbox, flag):
    ana, pro, relation, client = scoped(client_factory, engine, outbox, ('training',))
    seed_client(engine)
    for scope in ('nutrition', 'progress'):
        result = pro.get(f'{CLIENTS}/{client}/{scope}')
        assert result.status_code == 403 and result.json() == {'error': {'code': 'scope_not_granted'}}, scope
    assert reads(engine) == []
    assert pro.get(f'{CLIENTS}/{client}/training').status_code == 200
    assert [e.scope for e in reads(engine)] == ['training']


def test_a_member_who_is_not_a_client_looks_the_same_as_an_unknown_member(client_factory, engine, outbox, flag):
    ana, pro, relation, client = scoped(client_factory, engine, outbox, ('training', 'nutrition', 'progress'))
    make_member(client_factory, outbox, 'bob@example.com', 'Bob')
    other = member_id(engine, 'bob@example.com')
    for path in ('summary', 'training', 'nutrition', 'progress'):
        stranger = pro.get(f'{CLIENTS}/{other}/{path}')
        unknown = pro.get(f'{CLIENTS}/{uuid.uuid4()}/{path}')
        assert stranger.status_code == unknown.status_code == 404, path
        assert stranger.json() == unknown.json() == NOT_FOUND
    assert reads(engine) == []


def test_professional_routes_refuse_a_member_session_and_no_session(client_factory, engine, outbox, flag):
    ana, pro, relation, client = scoped(client_factory, engine, outbox, ('training',))
    anonymous = client_factory()
    for path in ('', f'/{client}/summary', f'/{client}/training', f'/{client}/nutrition', f'/{client}/progress'):
        none = anonymous.get(f'{CLIENTS}{path}')
        assert none.status_code == 401 and none.json()['error']['code'] == 'unauthenticated', path
        member = ana.get(f'{CLIENTS}{path}')
        assert member.status_code == 403 and member.json()['error']['code'] == 'not_a_professional', path
    assert reads(engine) == []


def test_the_professional_lists_clients_and_searches_by_name(client_factory, engine, outbox, flag):
    pro = professional(client_factory, engine)
    for email, name in (('ana@example.com', 'Ana Ruiz'), ('luis@example.com', 'Luis Gil'), ('eva@example.com', 'Eva Mora')):
        active_relation(client_factory, engine, outbox, member_email=email, name=name, pro=pro)
    eva = member_id(engine, 'eva@example.com')
    assert post(pro, f'{CLIENTS}/{eva}/end').status_code == 200
    active = pro.get(CLIENTS).json()
    assert sorted(c['name'] for c in active['items']) == ['Ana Ruiz', 'Luis Gil']
    assert active['active_count'] == 2 and active['limit'] == 20
    assert [c['name'] for c in pro.get(f'{CLIENTS}?q=ana').json()['items']] == ['Ana Ruiz']
    ended = pro.get(f'{CLIENTS}?status=ended').json()['items']
    assert [c['name'] for c in ended] == ['Eva Mora'] and ended[0]['status'] == 'ended'
    for item in active['items'] + ended:
        assert set(item) == {'id', 'name', 'scopes', 'status', 'started_at', 'ended_at'}
        assert item['started_at'] is not None
    assert pro.get(f'{CLIENTS}?status=other').status_code == 422


# Isolation from Comunidad and the assistant (T02)

def test_a_comunidad_block_does_not_touch_a_professional_relation(client_factory, engine, outbox, flag):
    from app.models import CommunityBlock, CommunityProfile
    ana, pro, relation, client = scoped(client_factory, engine, outbox, ('training',))
    seed_client(engine)
    pro_id = member_id(engine, 'coach@example.com')
    with Session(engine) as db:
        db.add(CommunityProfile(member_id=uuid.UUID(pro_id), pseudonym='coach-pseudo', handle='coach_pro'))
        db.commit()
    assert ana.put('/api/community/blocks/coach_pro', headers=headers(ana)).status_code == 204
    blocks = [(b.blocker_id, b.blocked_id) for b in rows(engine, CommunityBlock)]
    assert len(blocks) == 1
    assert [r.status for r in rows(engine, ProRelation)] == ['active']
    assert pro.get(f'{CLIENTS}/{client}/training').status_code == 200
    assert post(ana, f"{RELATIONS}/{relation['id']}/revoke").status_code == 200
    created = invite(ana, 'coach@example.com', ('training',))
    assert created.status_code == 201 and accept(pro, created.json()['id']).status_code == 200
    assert sorted(r.status for r in rows(engine, ProRelation)) == ['active', 'ended']
    assert [(b.blocker_id, b.blocked_id) for b in rows(engine, CommunityBlock)] == blocks
    assert pro.get(f'{CLIENTS}/{client}/training').status_code == 200


def test_comunidad_never_exposes_relations_or_scopes(client_factory, engine, outbox, flag):
    from app.models import Notification
    from tests.test_com import befriend, named, share
    ana, pro, relation, client = scoped(client_factory, engine, outbox, ('training', 'progress'))
    seed_client(engine)
    friend = named(client_factory, outbox, 'bea')
    share(friend, 'Bea', display_name='friends')
    share(ana, 'Ana Ruiz', display_name='friends', bio='friends', streak='friends')
    with Session(engine) as db:
        from app.models import CommunityProfile
        row = db.scalar(select(CommunityProfile).where(CommunityProfile.member_id == uuid.UUID(client)))
        row.handle = row.handle or 'ana_fit'
        db.commit()
        handle = row.handle
    befriend(friend, ana, handle)
    assert pro.get(f'{CLIENTS}/{client}/training').status_code == 200
    assert post(ana, f"{RELATIONS}/{relation['id']}/revoke").status_code == 200
    invite(ana, 'coach@example.com', ('nutrition',))
    bodies = [ana.get('/api/community/profile').text, ana.get('/api/community/profile/preview?as=friend').text,
              ana.get('/api/community/profile/preview?as=public').text, ana.get('/api/community/friends').text,
              ana.get('/api/notifications').text, ana.get('/api/notifications/unread-count').text,
              friend.get(f'/api/community/profiles/{handle}').text, friend.get('/api/community/friends').text]
    for text in bodies:
        for word in ('scope', 'professional', 'invitation', 'Coach', 'coach@example.com', 'grant', 'audit', 'specialty', 'trainer', 'ended_by'):
            assert word not in text, (word, text)
    with Session(engine) as db:
        groups = {n.group_name for n in db.scalars(select(Notification))}
    assert groups <= {'social'}
    assert Notification.__table__.c.group_name is not None


def test_the_assistant_never_exposes_relations_or_scopes(client_factory, engine, outbox, flag, monkeypatch, seeded):
    import json
    from pathlib import Path
    import app.ai
    from app.ai.read_tools import READ_TOOLS
    from tests.test_ai_chat import Scripted, answer, open_conversation, plan, send
    monkeypatch.setenv('FITOS_AI_ASSISTANT_ENABLED', 'true')
    monkeypatch.setenv('FITOS_AI_PROVIDER', 'fake')
    ana, pro, relation, client = scoped(client_factory, engine, outbox, ('training', 'progress'), pro_email='coach@example.com')
    assert pro.get(f'{CLIENTS}/{client}/training').status_code == 200
    assert not [t for t in READ_TOOLS if any(w in t for w in ('relation', 'grant', 'invitation', 'audit', 'professional', 'scope'))]
    source = '\n'.join(p.read_text() for p in Path(app.ai.__file__).parent.glob('*.py'))
    for name in ('ProRelation', 'ProGrant', 'ProInvitation', 'ProAuditEvent', 'pro_relations', 'pro_grants'):
        assert name not in source, name
    assert not re.search(r'app\.pro\b', source)
    provider = Scripted(plan(tools=[{'name': 'workout_summary'}]), answer('No tengo datos de quien puede ver tus datos.'))
    conversation = open_conversation(ana)
    result = send(ana, conversation, 'Quien puede ver mis datos?', provider)
    assert result.status_code == 200, result.text
    seen = json.dumps(provider.calls) + result.text + ana.get(f'/api/ai/conversations/{conversation}').text
    for word in ('Coach', 'coach@example.com', 'scope_not_granted', 'grants', 'pro_relations', 'invitation_accepted'):
        assert word not in seen, word


def test_the_invitation_email_carries_names_and_a_link_only(client_factory, engine, outbox, flag, pinned, fake_clock, monkeypatch):
    from datetime import date
    import socket
    from email import policy
    from email.parser import BytesParser
    from decimal import Decimal
    from aiosmtpd.controller import Controller
    from app.mail import SmtpMailer, get_mailer
    from app.main import app
    from app.models import BodyMeasurement, NutritionMeal, NutritionEntry, WorkoutSession
    ana = make_member(client_factory, outbox, 'ana@example.com', 'Ana')
    owner = member_id(engine, 'ana@example.com')
    with Session(engine) as db:
        member = uuid.UUID(owner)
        db.add(BodyMeasurement(member_id=member, date=date(2026, 1, 1), weight_kg=Decimal('83.7'), waist_cm=Decimal('91.3')))
        db.add(WorkoutSession(member_id=member, routine_name='Pierna secreta', started_at=fake_clock.value, finished_at=fake_clock.value))
        meal = NutritionMeal(member_id=member, name='Almuerzo secreto', position=99)
        db.add(meal)
        db.flush()
        db.add(NutritionEntry(member_id=member, meal_id=meal.id, date=date(2026, 1, 1), source='manual',
                              name='Comida secreta', kcal=Decimal('765.4'), protein=0, carbs=0, fat=0))
        db.commit()

    class Catcher:
        def __init__(self): self.messages = []
        async def handle_DATA(self, server, session, envelope):
            self.messages.append(envelope)
            return '250 OK'

    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    catcher = Catcher()
    controller = Controller(catcher, hostname='127.0.0.1', port=port)
    controller.start()
    app.dependency_overrides[get_mailer] = lambda: SmtpMailer('127.0.0.1', port)
    try:
        result = invite(ana, 'ana.coach@example.com', ('training', 'nutrition'))
    finally:
        app.dependency_overrides[get_mailer] = lambda: outbox
        controller.stop()
    assert result.status_code == 201, result.text
    assert len(catcher.messages) == 1
    envelope = catcher.messages[0]
    message = BytesParser(policy=policy.default).parsebytes(envelope.content)
    body, subject = message.get_body(preferencelist=('plain',)).get_content(), str(message['Subject'])
    assert envelope.rcpt_tos == ['ana.coach@example.com'] and message['To'] == 'ana.coach@example.com'
    assert 'Ana' in body and f'{settings.public_url}/invitacion/tok-1' in body
    assert '08/01/2026' in body
    for secret in ('training', 'nutrition', 'progress', 'scope', '83.7', '91.3', 'Pierna', 'kg', 'ana@example.com', '765.4', 'Comida secreta'):
        assert secret not in body + subject, secret
    # a refused invitation sends nothing, and a mail failure never undoes a created one
    assert invite(ana, 'ana.coach@example.com').status_code == 409 and invite(ana, 'bad').status_code == 422
    assert len(outbox.invitations) == 0

    def broken(*args): raise OSError('mail catcher down')
    monkeypatch.setattr(outbox, 'send_invitation', broken)
    assert invite(ana, 'other@example.com').status_code == 201
    assert count(engine, ProInvitation) == 2
