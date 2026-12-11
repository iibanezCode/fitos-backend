import re
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import flag_from_env, settings
from app.main import app
from app.models import CommunityAuditEvent, CommunityProfile, FriendRequest, Friendship, Member
from tests.test_acc_profile import profile as set_display_name
from tests.test_auth_session import login
from tests.test_rtn import headers

HANDLE = '/api/community/handle'
PROFILE = '/api/community/profile'


def member(client_factory, outbox, email, name=None):
    client = client_factory()
    client.post('/api/auth/register', json={'email': email, 'password': 'long password'})
    client.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(client, email=email).status_code == 200
    if name:
        assert set_display_name(client, display_name=name).status_code == 200
    return client


def put_handle(client, handle):
    return client.put(HANDLE, json={'handle': handle}, headers=headers(client))


def put_profile(client, **body):
    return client.put(PROFILE, json=body, headers=headers(client))


def test_a_handle_is_set_and_stored_in_lowercase(client_factory, outbox):
    ana = member(client_factory, outbox, 'a@example.com')
    result = put_handle(ana, 'Ana_Fit-9')
    assert result.status_code == 200, result.text
    assert result.json()['handle'] == 'ana_fit-9' and result.json()['handle_changed_at'] is None
    assert ana.get(PROFILE).json()['handle'] == 'ana_fit-9'


def test_an_invalid_handle_is_rejected(client_factory, outbox):
    ana = member(client_factory, outbox, 'a@example.com')
    cases = [('ab', 'length'), ('a' * 31, 'length'), ('1ana', 'format'), ('ana.fit', 'format'),
             ('_ana', 'format'), ('admin', 'reserved')]
    for handle, reason in cases:
        result = put_handle(ana, handle)
        assert result.status_code == 422, handle
        assert result.json() == {'error': {'code': 'invalid_handle', 'reason': reason}}, handle
    assert ana.get(PROFILE).json()['handle'] is None


def test_a_taken_handle_is_refused_without_regard_to_case(client_factory, outbox):
    ana = member(client_factory, outbox, 'a@example.com')
    other = member(client_factory, outbox, 'b@example.com')
    assert put_handle(ana, 'ana').status_code == 200
    result = put_handle(other, 'ANA')
    assert result.status_code == 409 and result.json() == {'error': {'code': 'handle_taken'}}
    assert ana.get(PROFILE).json()['handle'] == 'ana'
    assert other.get(PROFILE).json()['handle'] is None


def test_a_handle_changes_once_every_30_days(client_factory, outbox, fake_clock):
    ana = member(client_factory, outbox, 'a@example.com')
    fake_clock.value = datetime(2026, 1, 1, 9, 30, tzinfo=timezone.utc)
    assert put_handle(ana, 'ana').status_code == 200
    fake_clock.value = datetime(2026, 1, 5, 9, 30, tzinfo=timezone.utc)
    changed = put_handle(ana, 'ana_fit')
    assert changed.status_code == 200 and changed.json()['handle_changed_at'] == '2026-01-05T09:30:00Z'
    fake_clock.value = datetime(2026, 1, 20, 9, 30, tzinfo=timezone.utc)
    early = put_handle(ana, 'ana_two')
    assert early.status_code == 429
    assert early.json() == {'error': {'code': 'handle_change_too_soon', 'available_from': '2026-02-04T09:30:00Z'}}
    assert ana.get(PROFILE).json()['handle'] == 'ana_fit'
    assert ana.get(PROFILE).json()['handle_available_from'] == '2026-02-04T09:30:00Z'
    fake_clock.value = datetime(2026, 2, 4, 9, 30, tzinfo=timezone.utc)
    assert login(ana, email='a@example.com').status_code == 200
    later = put_handle(ana, 'ana_two')
    assert later.status_code == 200 and later.json()['handle'] == 'ana_two'
    assert later.json()['handle_available_from'] == '2026-03-06T09:30:00Z'


def test_every_field_is_private_by_default(client_factory, outbox):
    ana = member(client_factory, outbox, 'a@example.com', name='Ana')
    assert put_handle(ana, 'ana').status_code == 200
    result = ana.get(PROFILE)
    assert result.status_code == 200
    assert result.json() == {
        'handle': 'ana', 'display_name': 'Ana', 'initials': 'A', 'bio': None,
        'visibility': {'display_name': 'private', 'bio': 'private', 'streak': 'private', 'weekly_sessions': 'private'},
        'handle_changed_at': None, 'handle_available_from': None, 'public_profile_enabled': False}


def test_the_profile_and_its_visibility_are_saved(client_factory, outbox):
    ana = member(client_factory, outbox, 'a@example.com', name='Ana')
    assert put_handle(ana, 'ana').status_code == 200
    result = put_profile(ana, bio='Entreno por las mañanas', visibility={'display_name': 'friends', 'streak': 'friends'})
    assert result.status_code == 200, result.text
    expected = {'display_name': 'friends', 'bio': 'private', 'streak': 'friends', 'weekly_sessions': 'private'}
    assert result.json()['bio'] == 'Entreno por las mañanas' and result.json()['visibility'] == expected
    again = ana.get(PROFILE).json()
    assert again['bio'] == 'Entreno por las mañanas' and again['visibility'] == expected
    assert put_profile(ana, bio='  Con espacios  ').json()['bio'] == 'Con espacios'
    assert put_profile(ana, bio='   ').json()['bio'] is None
    assert ana.get(PROFILE).json()['visibility'] == expected
    # A profile that was never written is not created by reading it.
    new = member(client_factory, outbox, 'b@example.com')
    assert new.get(PROFILE).json()['handle'] is None


def test_an_invalid_profile_is_rejected(client_factory, outbox):
    ana = member(client_factory, outbox, 'a@example.com')
    result = put_profile(ana, bio='x' * 161, visibility={'streak': 'everyone'})
    assert result.status_code == 422
    assert result.json() == {'error': {'code': 'invalid_profile', 'fields': [
        {'field': 'bio', 'code': 'too_long'}, {'field': 'visibility.streak', 'code': 'invalid_value'}]}}
    saved = ana.get(PROFILE).json()
    assert saved['bio'] is None and saved['visibility']['streak'] == 'private'
    assert put_profile(ana, bio='x' * 160).json()['bio'] == 'x' * 160
    assert put_profile(ana, bio=' ' + 'y' * 160 + ' ').json()['bio'] == 'y' * 160


def test_the_public_profile_flag_is_off_by_default(client_factory, outbox, monkeypatch):
    ana = member(client_factory, outbox, 'a@example.com')
    assert flag_from_env(None) is False and flag_from_env('false') is False and flag_from_env('') is False
    assert all(flag_from_env(v) for v in ('true', 'TRUE', '1', 'yes'))
    assert ana.get(PROFILE).json()['public_profile_enabled'] is False
    monkeypatch.setattr(settings, 'public_profile_enabled', flag_from_env('true'))
    assert ana.get(PROFILE).json()['public_profile_enabled'] is True


def test_public_visibility_needs_the_flag(client_factory, outbox, monkeypatch):
    ana = member(client_factory, outbox, 'a@example.com')
    result = put_profile(ana, visibility={'display_name': 'public'})
    assert result.status_code == 422 and result.json() == {'error': {'code': 'public_profile_disabled'}}
    assert ana.get(PROFILE).json()['visibility']['display_name'] == 'private'
    monkeypatch.setattr(settings, 'public_profile_enabled', True)
    ok = put_profile(ana, visibility={'display_name': 'public'})
    assert ok.status_code == 200 and ok.json()['visibility']['display_name'] == 'public'
    monkeypatch.setattr(settings, 'public_profile_enabled', False)
    # The own profile shows the stored value; viewers get the friends projection in a later task.
    assert ana.get(PROFILE).json()['visibility']['display_name'] == 'public'


def test_a_visibility_change_is_audited(client_factory, outbox, engine):
    ana = member(client_factory, outbox, 'a@example.com', name='Ana')
    assert put_handle(ana, 'ana').status_code == 200
    assert put_profile(ana, bio='Nota privada', visibility={'display_name': 'friends'}).status_code == 200
    assert put_profile(ana, visibility={'display_name': 'friends'}).status_code == 200
    with Session(engine) as db:
        events = db.scalars(select(CommunityAuditEvent)).all()
        assert len(events) == 1
        event = events[0]
        assert event.event == 'visibility_changed' and event.at is not None and len(event.actor) == 32
        dump = ' '.join(str(getattr(event, c.name)) for c in CommunityAuditEvent.__table__.columns).lower()
        assert 'ana' not in dump.replace(event.actor, '') and 'example.com' not in dump and 'nota' not in dump


def test_the_avatar_is_generated_initials(client_factory, outbox):
    cases = [('a@example.com', 'María José Pérez', 'mj_perez', 'MJ'), ('b@example.com', 'Ana', 'ana', 'A'),
             ('c@example.com', None, 'zed', 'Z'), ('d@example.com', 'Álvaro', 'alvaro', 'Á')]
    for email, name, handle, initials in cases:
        client = member(client_factory, outbox, email, name=name)
        assert put_handle(client, handle).status_code == 200
        assert client.get(PROFILE).json()['initials'] == initials, email
    spec = app.openapi()
    community = [p for p in spec['paths'] if p.startswith('/api/community')]
    assert {'/api/community/profile', '/api/community/handle'} <= set(community)
    assert not any('avatar' in p or 'photo' in p for p in community)


REQUESTS = '/api/community/friend-requests'
FRIENDS = '/api/community/friends'


def named(client_factory, outbox, handle, email=None):
    client = member(client_factory, outbox, email or f'{handle}@example.com')
    assert put_handle(client, handle).status_code == 200
    return client


def send(client, handle):
    return client.post(REQUESTS, json={'handle': handle}, headers=headers(client))


def accept(client, request_id):
    return client.post(f'{REQUESTS}/{request_id}/accept', headers=headers(client))


def decline(client, request_id):
    return client.post(f'{REQUESTS}/{request_id}/decline', headers=headers(client))


def befriend(sender, recipient, handle):
    created = send(sender, handle)
    assert created.status_code == 201, created.text
    assert accept(recipient, created.json()['id']).status_code == 200
    return created.json()['id']


def handles(client, path=FRIENDS):
    return [item['handle'] for item in client.get(path).json()['items']]


def test_a_friend_request_is_sent_by_handle(client_factory, outbox):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    assert set_display_name(bea, display_name='Beatriz Secreta').status_code == 200
    result = send(ana, 'BEA')
    assert result.status_code == 201, result.text
    body = result.json()
    assert body['status'] == 'pending' and body['to'] == {'handle': 'bea'} and body['created_at'].endswith('Z')
    outgoing = ana.get(REQUESTS).json()['outgoing']
    assert [(r['id'], r['to']) for r in outgoing] == [(body['id'], {'handle': 'bea'})]
    incoming = bea.get(REQUESTS).json()['incoming']
    assert incoming == [{'id': body['id'], 'from': {'handle': 'ana'}, 'created_at': body['created_at']}]
    assert 'Beatriz' not in ana.get(REQUESTS).text and ana.get(REQUESTS).json()['incoming'] == []


def test_a_request_needs_the_sender_handle(client_factory, outbox, engine):
    nobody = member(client_factory, outbox, 'n@example.com')
    named(client_factory, outbox, 'bea')
    result = send(nobody, 'bea')
    assert result.status_code == 409 and result.json() == {'error': {'code': 'handle_required'}}
    with Session(engine) as db:
        assert db.scalars(select(FriendRequest)).all() == []


def test_a_request_to_nobody_or_to_oneself_is_refused(client_factory, outbox):
    ana = named(client_factory, outbox, 'ana')
    missing = send(ana, 'nadie')
    assert missing.status_code == 404 and missing.json() == {'error': {'code': 'not_found'}}
    own = send(ana, 'ana')
    assert own.status_code == 422 and own.json() == {'error': {'code': 'self_request'}}
    assert ana.get(REQUESTS).json() == {'incoming': [], 'outgoing': []}


def test_duplicate_requests_and_friends_are_refused(client_factory, outbox, engine):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    dan = named(client_factory, outbox, 'dan')
    eli = named(client_factory, outbox, 'eli')
    first = send(ana, 'bea').json()['id']
    incoming = send(dan, 'ana').json()['id']
    befriend(eli, ana, 'ana')
    again = send(ana, 'bea')
    assert again.status_code == 409 and again.json() == {'error': {'code': 'request_exists', 'id': first}}
    crossed = send(ana, 'dan')
    assert crossed.status_code == 409 and crossed.json() == {'error': {'code': 'request_incoming', 'id': incoming}}
    friend = send(ana, 'eli')
    assert friend.status_code == 409 and friend.json() == {'error': {'code': 'already_friends'}}
    with Session(engine) as db:
        assert len(db.scalars(select(FriendRequest)).all()) == 3
    assert [r['id'] for r in ana.get(REQUESTS).json()['outgoing']] == [first]


def test_a_request_is_accepted_and_both_become_friends(client_factory, outbox):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    request_id = send(ana, 'bea').json()['id']
    result = accept(bea, request_id)
    assert result.status_code == 200, result.text
    assert result.json()['handle'] == 'ana' and result.json()['since'].endswith('Z')
    assert handles(ana) == ['bea'] and handles(bea) == ['ana']
    for client in (ana, bea):
        assert client.get(REQUESTS).json() == {'incoming': [], 'outgoing': []}
    assert accept(bea, request_id).status_code == 409
    assert accept(ana, request_id).status_code == 404


def test_a_declined_request_is_not_announced(client_factory, outbox):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    request_id = send(ana, 'bea').json()['id']
    result = decline(bea, request_id)
    assert result.status_code == 204 and result.content == b''
    assert handles(ana) == [] and handles(bea) == []
    assert ana.get(REQUESTS).json() == {'incoming': [], 'outgoing': []}
    assert bea.get(REQUESTS).json() == {'incoming': [], 'outgoing': []}
    assert decline(bea, request_id).status_code == 409
    assert 'declin' not in ana.get(REQUESTS).text.lower()
    # No notification of any kind exists for the sender (notifications arrive with the notifications task).
    assert 'friend_request' not in ana.get('/api/notifications').text


def test_a_sender_cancels_a_request(client_factory, outbox):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    request_id = send(ana, 'bea').json()['id']
    cancelled = ana.delete(f'{REQUESTS}/{request_id}', headers=headers(ana))
    assert cancelled.status_code == 204
    assert bea.get(REQUESTS).json()['incoming'] == [] and ana.get(REQUESTS).json()['outgoing'] == []
    assert accept(bea, request_id).status_code == 404
    assert handles(bea) == []
    assert ana.delete(f'{REQUESTS}/{request_id}', headers=headers(ana)).status_code == 409


def test_requests_are_limited_per_day_and_per_target(client_factory, outbox, fake_clock):
    ana = named(client_factory, outbox, 'ana')
    targets = [named(client_factory, outbox, f'friend{i}') for i in range(10)]
    for i in range(10):
        assert send(ana, f'friend{i}').status_code == 201, i
    named(client_factory, outbox, 'eleventh')
    result = send(ana, 'eleventh')
    assert result.status_code == 429
    assert result.json()['error']['code'] == 'rate_limited' and result.json()['error']['scope'] == 'daily'
    assert result.json()['error']['retry_after_s'] > 0
    zoe = named(client_factory, outbox, 'zoe')
    bea = named(client_factory, outbox, 'bea')
    for day in (1, 3, 10):
        fake_clock.value = datetime(2026, 1, day, 12, 0, tzinfo=timezone.utc)
        assert login(zoe, email='zoe@example.com').status_code == 200
        assert login(bea, email='bea@example.com').status_code == 200
        created = send(zoe, 'bea')
        assert created.status_code == 201, (day, created.text)
        assert decline(bea, created.json()['id']).status_code == 204
    fake_clock.value = datetime(2026, 1, 20, 12, 0, tzinfo=timezone.utc)
    assert login(zoe, email='zoe@example.com').status_code == 200
    target = send(zoe, 'bea')
    assert target.status_code == 429
    assert target.json()['error']['scope'] == 'target' and target.json()['error']['retry_after_s'] > 0
    fake_clock.value = datetime(2026, 2, 4, 12, 0, tzinfo=timezone.utc)
    assert login(zoe, email='zoe@example.com').status_code == 200
    assert send(zoe, 'bea').status_code == 201


def test_a_member_has_at_most_100_friends(client_factory, outbox, engine):
    ana = named(client_factory, outbox, 'ana')
    last = named(client_factory, outbox, 'last')
    other = named(client_factory, outbox, 'other')
    with Session(engine) as db:
        ana_id = db.scalar(select(CommunityProfile.member_id).where(CommunityProfile.handle == 'ana'))
        last_id = db.scalar(select(CommunityProfile.member_id).where(CommunityProfile.handle == 'last'))
        for i in range(100):
            friend = Member(email=f'f{i}@example.com', password_hash='x')
            db.add(friend)
            db.flush()
            low, high = sorted((ana_id, friend.id), key=lambda v: v.int)
            db.add(Friendship(member_low_id=low, member_high_id=high, since=datetime(2026, 1, 1, tzinfo=timezone.utc)))
        db.add(FriendRequest(sender_id=ana_id, recipient_id=last_id, status='pending',
                             created_at=datetime(2026, 1, 1, tzinfo=timezone.utc)))
        db.commit()
        pending_id = db.scalar(select(FriendRequest.id).where(FriendRequest.status == 'pending'))
    refused = accept(last, str(pending_id))
    assert refused.status_code == 409 and refused.json() == {'error': {'code': 'friend_limit'}}
    again = send(ana, 'other')
    assert again.status_code == 409 and again.json() == {'error': {'code': 'friend_limit'}}
    toward = send(other, 'ana')
    assert toward.status_code == 409 and toward.json() == {'error': {'code': 'friend_limit'}}
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Friendship)) == 100


def test_friends_are_listed_by_handle_without_ranking(client_factory, outbox):
    ana = named(client_factory, outbox, 'ana')
    for handle in ('dan', 'bea', 'cris'):
        other = named(client_factory, outbox, handle)
        befriend(other, ana, 'ana')
    result = ana.get(FRIENDS)
    assert result.status_code == 200
    items = result.json()['items']
    assert [i['handle'] for i in items] == ['bea', 'cris', 'dan']
    assert all(i['since'].endswith('Z') for i in items)
    assert set(result.json()) == {'items'}
    for item in items:
        assert set(item) == {'handle', 'since', 'profile'}
    text = result.text.lower()
    assert not any(word in text for word in ('rank', 'score', 'follower'))


def test_a_friend_is_removed_for_both(client_factory, outbox):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    befriend(ana, bea, 'bea')
    assert handles(ana) == ['bea'] and handles(bea) == ['ana']
    result = ana.delete(f'{FRIENDS}/bea', headers=headers(ana))
    assert result.status_code == 204
    assert handles(ana) == [] and handles(bea) == []
    for client in (ana, bea):
        assert client.get(REQUESTS).json() == {'incoming': [], 'outgoing': []}
    assert ana.delete(f'{FRIENDS}/bea', headers=headers(ana)).status_code == 404
    assert bea.delete(f'{FRIENDS}/ana', headers=headers(bea)).status_code == 404
    assert ana.delete(f'{FRIENDS}/nadie', headers=headers(ana)).status_code == 404


def test_there_are_no_followers_feed_search_or_messages(client_factory, outbox):
    contract = Path('contracts/community-api.md').read_text()
    allowed = set()
    for method, path in re.findall(r'^\| `(GET|POST|PUT|DELETE) (/[^`]*)`', contract, flags=re.M):
        allowed.add((method, re.sub(r'\{[^}]*\}', '{}', path.split('?')[0].replace('\\|', '|'))))
    assert ('POST', '/community/friend-requests') in allowed and ('GET', '/notifications') in allowed
    spec = app.openapi()
    found = set()
    for path, methods in spec['paths'].items():
        if not path.startswith(('/api/community', '/api/notifications')):
            continue
        for method in methods:
            found.add((method.upper(), re.sub(r'\{[^}]*\}', '{}', path.removeprefix('/api'))))
    assert ('POST', '/community/friend-requests') in found
    assert found <= allowed, found - allowed
    forbidden = ('follow', 'feed', 'rank', 'comment', 'message', 'search', 'director', 'suggest')
    assert not [p for _, p in found if any(word in p for word in forbidden)]
