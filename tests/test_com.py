import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import flag_from_env, settings
from app.main import app
from app.community import reports as report_rules
from app.community.purge import purge_member_community
from app.security import throttle
from app.mail import SmtpMailer, get_mailer
from app.models import CommunityAuditEvent, CommunityBlock, CommunityProfile, CommunityReport, FriendRequest, Friendship, Member, Notification
from tests.test_acc_profile import profile as set_display_name
from tests.test_auth_session import login
from app.models import AiConversation, NutritionTarget, WorkoutSession
from tests.test_rtn import create as create_routine, headers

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
NOTIFICATIONS = '/api/notifications'
BLOCKS = '/api/community/blocks'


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
    page = ana.get(NOTIFICATIONS).json()
    assert page['items'] == [] and page['unread_count'] == 0 and ana.get(NOTIFICATIONS + '/unread-count').json() == {'unread_count': 0}
    # Declining deletes nothing: the recipient keeps the notification of the request (the contract is silent here).
    assert [n['type'] for n in bea.get(NOTIFICATIONS).json()['items']] == ['friend_request_received']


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
    others = {}
    for handle in ('dan', 'bea', 'cris'):
        others[handle] = named(client_factory, outbox, handle)
        befriend(others[handle], ana, 'ana')
    result = ana.get(FRIENDS)
    assert result.status_code == 200
    items = result.json()['items']
    assert [i['handle'] for i in items] == ['bea', 'cris', 'dan']
    assert all(i['since'].endswith('Z') for i in items)
    assert set(result.json()) == {'items'}
    for item in items:
        assert set(item) == {'handle', 'since', 'profile'}
        assert item['profile'] == {}
    text = result.text.lower()
    assert not any(word in text for word in ('rank', 'score', 'follower'))
    assert set_display_name(others['bea'], display_name='Bea Lopez').status_code == 200
    assert put_profile(others['bea'], visibility={'display_name': 'friends'}).status_code == 200
    shared = {i['handle']: i['profile'] for i in ana.get(FRIENDS).json()['items']}
    assert shared == {'bea': {'display_name': 'Bea Lopez', 'initials': 'BL'}, 'cris': {}, 'dan': {}}


def test_a_friend_is_removed_for_both(client_factory, outbox):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    befriend(ana, bea, 'bea')
    assert handles(ana) == ['bea'] and handles(bea) == ['ana']
    before = {ana: ana.get(NOTIFICATIONS).json()['items'], bea: bea.get(NOTIFICATIONS).json()['items']}
    result = ana.delete(f'{FRIENDS}/bea', headers=headers(ana))
    assert result.status_code == 204
    assert handles(ana) == [] and handles(bea) == []
    for client in (ana, bea):
        assert client.get(REQUESTS).json() == {'incoming': [], 'outgoing': []}
    assert ana.delete(f'{FRIENDS}/bea', headers=headers(ana)).status_code == 404
    assert bea.delete(f'{FRIENDS}/ana', headers=headers(bea)).status_code == 404
    assert ana.delete(f'{FRIENDS}/nadie', headers=headers(ana)).status_code == 404
    for client in (ana, bea):
        page = client.get(NOTIFICATIONS).json()
        assert page['items'] == before[client] and page['unread_count'] == len(before[client])
    assert lookup(bea, 'ana').status_code == 404
    assert lookup(ana, 'bea').status_code == 404


def test_there_are_no_followers_feed_search_or_messages(client_factory, outbox):
    contract = Path('contracts/community-api.md').read_text()
    allowed = set()
    for method, path in re.findall(r'^\| `(GET|POST|PUT|DELETE) (/[^`]*)`', contract, flags=re.M):
        allowed.add((method, re.sub(r'\{[^}]*\}', '{}', path.split('?')[0].replace('\\|', '|'))))
    # The profile lookup is specified in prose (its own section), not in a route table.
    assert '`GET /community/profiles/{handle}`' in contract
    allowed.add(('GET', '/community/profiles/{}'))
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
    assert not [p for _, p in found if 'purge' in p or p.startswith('/community/reports/')]
    assert callable(purge_member_community)
    forbidden = ('follow', 'feed', 'rank', 'comment', 'message', 'search', 'director', 'suggest')
    assert not [p for _, p in found if any(word in p for word in forbidden)]


PROFILES = '/api/community/profiles'
PREVIEW = '/api/community/profile/preview'
ALLOWED = {'handle', 'relation', 'display_name', 'initials', 'bio', 'streak_weeks', 'sessions_this_week'}
NOW = datetime(2026, 1, 8, 12, 0, tzinfo=timezone.utc)


def share(client, name=None, **visibility):
    if name:
        assert set_display_name(client, display_name=name).status_code == 200
    assert put_profile(client, visibility=visibility).status_code == 200


def lookup(client, handle):
    return client.get(f'{PROFILES}/{handle}')


def member_id(engine, handle):
    with Session(engine) as db:
        return db.scalar(select(CommunityProfile.member_id).where(CommunityProfile.handle == handle))


def train(engine, handle, days):
    with Session(engine) as db:
        owner = db.scalar(select(CommunityProfile.member_id).where(CommunityProfile.handle == handle))
        for day in days:
            start = datetime.combine(day, time(10, 0), tzinfo=timezone.utc)
            db.add(WorkoutSession(member_id=owner, routine_name='Fuerza', started_at=start,
                                  finished_at=start + timedelta(minutes=45)))
        db.commit()


def weeks(*mondays):
    return [date.fromisoformat(m) + timedelta(days=d) for m in mondays for d in (0, 2, 4)]


def flag(monkeypatch, value):
    monkeypatch.setattr(settings, 'public_profile_enabled', value)


def test_a_friend_sees_the_friends_fields(client_factory, outbox, engine, fake_clock):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    befriend(bea, ana, 'ana')
    assert put_profile(ana, bio='Entreno por las mañanas').status_code == 200
    share(ana, 'Ana', display_name='friends', streak='friends', weekly_sessions='friends')
    train(engine, 'ana', weeks('2025-12-08', '2025-12-15', '2025-12-22', '2025-12-29')
          + [date(2026, 1, 5), date(2026, 1, 7)])
    fake_clock.value = NOW
    result = lookup(bea, 'ana')
    assert result.status_code == 200, result.text
    assert result.json() == {'handle': 'ana', 'relation': 'friend', 'display_name': 'Ana', 'initials': 'A',
                             'streak_weeks': 4, 'sessions_this_week': 2}
    assert 'bio' not in result.json()


def test_a_private_profile_is_invisible_to_a_friend(client_factory, outbox):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    befriend(bea, ana, 'ana')
    known, unknown = lookup(bea, 'ana'), lookup(bea, 'nadie')
    assert known.status_code == unknown.status_code == 404
    assert known.json() == unknown.json() == {'error': {'code': 'not_found'}}
    assert known.content == unknown.content
    assert dict(known.headers) == dict(unknown.headers)
    assert known.headers['cache-control'] == 'private, no-store'


def test_a_non_friend_sees_only_public_fields(client_factory, outbox, monkeypatch):
    flag(monkeypatch, True)
    ana = named(client_factory, outbox, 'ana')
    cris = named(client_factory, outbox, 'cris')
    assert put_profile(ana, bio='Privada').status_code == 200
    share(ana, 'Ana', display_name='public', streak='friends')
    result = lookup(cris, 'ana')
    assert result.status_code == 200
    assert result.json() == {'handle': 'ana', 'relation': 'none', 'display_name': 'Ana', 'initials': 'A'}


def test_an_anonymous_visitor_sees_public_fields_and_noindex(client_factory, outbox, engine, fake_clock, monkeypatch):
    flag(monkeypatch, True)
    ana = named(client_factory, outbox, 'ana')
    share(ana, 'Ana', display_name='public', weekly_sessions='public')
    train(engine, 'ana', [date(2026, 1, 5), date(2026, 1, 6), date(2026, 1, 7)])
    fake_clock.value = NOW
    visitor = client_factory()
    assert not visitor.cookies
    result = lookup(visitor, 'ana')
    assert result.status_code == 200
    assert result.json() == {'handle': 'ana', 'relation': 'none', 'display_name': 'Ana', 'initials': 'A',
                             'sessions_this_week': 3}
    assert result.headers['x-robots-tag'] == 'noindex, nofollow'
    assert result.headers['cache-control'] == 'private, no-store'


def test_with_the_flag_off_public_means_friends(client_factory, outbox, monkeypatch):
    flag(monkeypatch, True)
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    cris = named(client_factory, outbox, 'cris')
    befriend(bea, ana, 'ana')
    share(ana, 'Ana', display_name='public')
    assert lookup(client_factory(), 'ana').status_code == 200
    flag(monkeypatch, False)
    for stranger in (client_factory(), cris):
        refused = lookup(stranger, 'ana')
        assert refused.status_code == 404 and refused.json() == {'error': {'code': 'not_found'}}
    seen = lookup(bea, 'ana')
    assert seen.status_code == 200 and seen.json()['display_name'] == 'Ana' and seen.json()['relation'] == 'friend'


def test_the_profile_never_exposes_health_data(client_factory, outbox, engine, seeded):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    befriend(bea, ana, 'ana')
    assert put_profile(ana, bio='Hola').status_code == 200
    share(ana, 'Ana', display_name='friends', bio='friends', streak='friends', weekly_sessions='friends')
    for body in ({'weight_kg': 78.4, 'waist_cm': 84.0},):
        assert ana.post('/api/measurements', json={'date': '2026-01-01', **body}, headers=headers(ana)).status_code == 201
    create_routine(ana, 'Rutina secreta')
    owner = member_id(engine, 'ana')
    with Session(engine) as db:
        db.add(NutritionTarget(member_id=owner, kcal=2200, protein=150, carbs=250, fat=70,
                               effective_from=date(2026, 1, 1)))
        db.add(AiConversation(member_id=owner, title='Dieta de 2200'))
        db.commit()
    # bea reads the real profile and the list; the preview is the owner's own, so ana reads it
    bodies = [lookup(bea, 'ana'), bea.get(FRIENDS), ana.get(PREVIEW + '?as=friend')]
    assert all(b.status_code == 200 for b in bodies)
    assert set(bodies[0].json()) == ALLOWED
    assert set(bodies[1].json()['items'][0]['profile']) == ALLOWED - {'handle', 'relation'}
    assert set(bodies[2].json()['profile']) == ALLOWED - {'relation'}
    for body in bodies:
        for secret in ('78.4', '84.0', '2200', 'Rutina secreta', 'Dieta'):
            assert secret not in body.text, secret


def test_the_streak_and_the_week_sessions_come_from_training(client_factory, outbox, engine, fake_clock):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    zed = named(client_factory, outbox, 'zed')
    for owner in (ana, zed):
        befriend(bea, owner, 'ana' if owner is ana else 'zed')
        share(owner, streak='friends', weekly_sessions='friends')
    train(engine, 'ana', weeks('2025-12-08', '2025-12-15', '2025-12-22') + [date(2025, 12, 29), date(2025, 12, 31),
          date(2026, 1, 4), date(2026, 1, 5), date(2026, 1, 7)])
    fake_clock.value = NOW
    with Session(engine) as db:
        deleted = db.scalars(select(WorkoutSession).where(WorkoutSession.started_at ==
                             datetime(2026, 1, 7, 10, 0, tzinfo=timezone.utc))).one()
        deleted.deleted_at = NOW
        db.add(WorkoutSession(member_id=member_id(engine, 'ana'), routine_name='Borrador',
                              started_at=datetime(2026, 1, 6, 10, 0, tzinfo=timezone.utc)))
        db.commit()
    train(engine, 'ana', [date(2026, 1, 7)])
    seen = lookup(bea, 'ana').json()
    assert seen['sessions_this_week'] == 2 and seen['streak_weeks'] == 4
    assert seen['streak_weeks'] == ana.get('/api/progress/training').json()['streak']['current_weeks']
    empty = lookup(bea, 'zed').json()
    assert empty['streak_weeks'] == 0 and empty['sessions_this_week'] == 0


def test_the_friend_list_shows_what_each_friend_shares(client_factory, outbox, engine, fake_clock):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    cris = named(client_factory, outbox, 'cris')
    befriend(bea, ana, 'ana')
    befriend(cris, ana, 'ana')
    assert put_profile(bea, bio='Oculta').status_code == 200
    share(bea, streak='friends')
    train(engine, 'bea', weeks('2025-12-22', '2025-12-29'))
    fake_clock.value = NOW
    items = ana.get(FRIENDS).json()['items']
    assert [i['handle'] for i in items] == ['bea', 'cris']
    assert items[0]['profile'] == {'streak_weeks': 2}
    assert items[1]['profile'] == {}


def test_the_preview_shows_exactly_what_a_visitor_sees(client_factory, outbox, monkeypatch):
    flag(monkeypatch, True)
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    cris = named(client_factory, outbox, 'cris')
    befriend(bea, ana, 'ana')
    share(ana, 'Ana', display_name='public', streak='friends')
    stranger, friend = lookup(cris, 'ana').json(), lookup(bea, 'ana').json()
    public, friends_view = ana.get(PREVIEW + '?as=public'), ana.get(PREVIEW + '?as=friend')
    assert public.status_code == friends_view.status_code == 200
    assert public.json() == {'as': 'public', 'visible': True,
                             'profile': {k: v for k, v in stranger.items() if k != 'relation'}}
    assert friends_view.json() == {'as': 'friend', 'visible': True,
                                   'profile': {k: v for k, v in friend.items() if k != 'relation'}}
    assert 'streak_weeks' in friends_view.json()['profile'] and 'streak_weeks' not in public.json()['profile']
    quiet = named(client_factory, outbox, 'quiet')
    for kind in ('public', 'friend'):
        assert quiet.get(f'{PREVIEW}?as={kind}').json() == {'as': kind, 'visible': False, 'profile': None}
    assert ana.get(PREVIEW + '?as=other').status_code == 422
    assert ana.get(PREVIEW).json() == {'error': {'code': 'invalid_request'}}


def test_the_owner_sees_all_fields_of_their_own_profile(client_factory, outbox):
    ana = named(client_factory, outbox, 'ana')
    assert put_profile(ana, bio='Mi bio').status_code == 200
    assert set_display_name(ana, display_name='Ana').status_code == 200
    result = lookup(ana, 'ana')
    assert result.status_code == 200
    assert result.json() == {'handle': 'ana', 'relation': 'self', 'display_name': 'Ana', 'initials': 'A',
                             'bio': 'Mi bio', 'streak_weeks': 0, 'sessions_this_week': 0}


def test_profile_lookups_are_rate_limited_per_ip(client_factory, outbox, fake_clock):
    ana = named(client_factory, outbox, 'ana')
    throttle.reset()
    for i in range(60):
        assert lookup(ana, 'nadie').status_code == 404, i
    limited = lookup(ana, 'nadie')
    assert limited.status_code == 429
    assert limited.json()['error']['code'] == 'rate_limited' and limited.json()['error']['retry_after_s'] > 0
    assert limited.headers['cache-control'] == 'private, no-store'
    fake_clock.advance(timedelta(seconds=61))
    assert lookup(ana, 'nadie').status_code == 404


def test_handle_changes_and_friend_requests_are_rate_limited_per_ip(client_factory, outbox, fake_clock, engine):
    ana = named(client_factory, outbox, 'ana')
    throttle.reset()
    for i in range(30):
        assert put_handle(ana, 'ana').status_code == 200, i
        assert send(ana, 'nadie').status_code == 404, i
    for call in (lambda: put_handle(ana, 'ana'), lambda: send(ana, 'nadie')):
        limited = call()
        assert limited.status_code == 429
        error = limited.json()['error']
        assert error['code'] == 'rate_limited' and error['retry_after_s'] > 0 and 'scope' not in error
    assert put_handle(ana, 'ana_fit').status_code == 429
    assert ana.get(PROFILE).json()['handle'] == 'ana'
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(FriendRequest)) == 0
    fake_clock.advance(timedelta(seconds=61))
    assert put_handle(ana, 'ana').status_code == 200
    assert send(ana, 'nadie').status_code == 404


def test_a_released_handle_is_not_found(client_factory, outbox, fake_clock, monkeypatch):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    befriend(bea, ana, 'ana')
    share(ana, 'Ana', display_name='friends')
    assert lookup(bea, 'ana').status_code == 200
    assert put_handle(ana, 'ana_fit').status_code == 200
    old = lookup(bea, 'ana')
    assert old.status_code == 404 and old.json() == {'error': {'code': 'not_found'}} and 'location' not in old.headers
    assert lookup(bea, 'ana_fit').status_code == 200


def block(client, handle):
    return client.put(f'{BLOCKS}/{handle}', headers=headers(client))


def unblock(client, handle):
    return client.delete(f'{BLOCKS}/{handle}', headers=headers(client))


def blocked_handles(client):
    return [item['handle'] for item in client.get(BLOCKS).json()['items']]


def notices(client):
    return client.get(NOTIFICATIONS).json()


def mark(client, body):
    return client.post(f'{NOTIFICATIONS}/read', json=body, headers=headers(client))


def add_notifications(engine, handle, count, start=NOW, actor=None):
    owner = member_id(engine, handle)
    with Session(engine) as db:
        rows = [Notification(member_id=owner, actor_id=member_id(engine, actor) if actor else None,
                             type='friend_request_accepted', group_name='social', is_read=False,
                             created_at=start + timedelta(minutes=i)) for i in range(count)]
        db.add_all(rows)
        db.commit()
        return [str(r.id) for r in rows]


def test_a_block_works_at_once_in_both_directions(client_factory, outbox, engine, fake_clock):
    ana, bea, cris, dan = (named(client_factory, outbox, h) for h in ('ana', 'bea', 'cris', 'dan'))
    share(ana, 'Ana', display_name='friends')
    share(bea, 'Bea', display_name='friends')
    befriend(ana, bea, 'bea')
    assert lookup(bea, 'ana').status_code == 200 and lookup(ana, 'bea').status_code == 200
    assert send(cris, 'ana').status_code == 201 and send(ana, 'dan').status_code == 201
    for handle in ('bea', 'cris', 'dan'):
        result = block(ana, handle)
        assert result.status_code == 204 and result.content == b'', handle
    assert handles(ana) == [] and handles(bea) == []
    for client in (ana, cris, dan):
        assert client.get(REQUESTS).json() == {'incoming': [], 'outgoing': []}
    assert lookup(bea, 'ana').status_code == 404 and lookup(ana, 'bea').status_code == 404
    unknown = lookup(bea, 'nadie')
    for blocked in (lookup(bea, 'ana'), lookup(ana, 'bea')):
        assert blocked.json() == unknown.json() == {'error': {'code': 'not_found'}}
        assert blocked.headers['cache-control'] == unknown.headers['cache-control'] == 'private, no-store'
    anonymous = client_factory()
    assert lookup(anonymous, 'bea').status_code == 404
    # The cancelled requests still count toward the daily limit, and none is pending.
    with Session(engine) as db:
        states = {(r.status) for r in db.scalars(select(FriendRequest))}
        assert states == {'accepted', 'cancelled'}
    assert unblock(ana, 'bea').status_code == 204
    assert lookup(bea, 'ana').status_code == 404 and handles(ana) == []
    for client in (ana, bea):
        assert client.get(BLOCKS).status_code == 200
    anon = client_factory()
    for call in (lambda: anon.get(BLOCKS), lambda: anon.put(f'{BLOCKS}/ana'), lambda: anon.delete(f'{BLOCKS}/ana')):
        assert call().status_code == 401


def test_a_block_prevents_requests(client_factory, outbox, engine):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    assert block(ana, 'bea').status_code == 204
    unknown = send(bea, 'nadie')
    refused = send(bea, 'ana')
    assert refused.status_code == 404 and refused.json() == unknown.json() == {'error': {'code': 'not_found'}}
    own = send(ana, 'bea')
    assert own.status_code == 409 and own.json() == {'error': {'code': 'blocked'}}
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(FriendRequest)) == 0
        assert db.scalar(select(func.count()).select_from(Notification)) == 0
    # Blocked requests consume no quota: after unblocking, a request is accepted with all counters intact.
    assert unblock(ana, 'bea').status_code == 204
    assert send(ana, 'bea').status_code == 201


def test_blocks_are_listed_and_removed(client_factory, outbox, fake_clock):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    named(client_factory, outbox, 'cris')
    befriend(ana, bea, 'bea')
    assert block(ana, 'bea').status_code == 204
    fake_clock.advance(timedelta(minutes=1))
    assert block(ana, 'cris').status_code == 204
    listed = ana.get(BLOCKS).json()['items']
    assert [i['handle'] for i in listed] == ['cris', 'bea'] and all(i['created_at'].endswith('Z') for i in listed)
    assert bea.get(BLOCKS).json() == {'items': []}
    assert unblock(ana, 'bea').status_code == 204
    assert blocked_handles(ana) == ['cris']
    assert handles(ana) == [] and handles(bea) == []
    assert unblock(ana, 'bea').status_code == 404
    assert unblock(ana, 'nadie').status_code == 404


def test_blocking_oneself_is_refused_and_repeating_is_harmless(client_factory, outbox, engine):
    ana = named(client_factory, outbox, 'ana')
    named(client_factory, outbox, 'bea')
    own = block(ana, 'ana')
    assert own.status_code == 422 and own.json() == {'error': {'code': 'self_block'}}
    nobody = block(ana, 'nadie')
    assert nobody.status_code == 404 and nobody.json() == {'error': {'code': 'not_found'}}
    assert block(ana, 'bea').status_code == 204 and block(ana, 'bea').status_code == 204
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(CommunityBlock)) == 1
    assert blocked_handles(ana) == ['bea']


def test_a_block_deletes_the_notifications_of_the_pair(client_factory, outbox):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    cris = named(client_factory, outbox, 'cris')
    befriend(ana, bea, 'bea')
    assert send(cris, 'bea').status_code == 201
    assert [n['type'] for n in notices(ana)['items']] == ['friend_request_accepted'] and notices(ana)['unread_count'] == 1
    assert notices(bea)['unread_count'] == 2
    assert block(bea, 'ana').status_code == 204
    page = notices(ana)
    assert page['items'] == [] and page['unread_count'] == 0
    page = notices(bea)
    assert [n['payload']['handle'] for n in page['items']] == ['cris'] and page['unread_count'] == 1
    assert bea.get(f'{NOTIFICATIONS}/unread-count').json() == {'unread_count': 1}


def test_a_request_notifies_the_recipient(client_factory, outbox):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    request_id = send(ana, 'bea').json()['id']
    page = notices(bea)
    assert page['unread_count'] == 1 and page['next_cursor'] is None and len(page['items']) == 1
    item = page['items'][0]
    assert item['type'] == 'friend_request_received' and item['group'] == 'social' and item['read'] is False
    assert item['payload'] == {'request_id': request_id, 'handle': 'ana'} and item['created_at'].endswith('Z')
    assert set(item) == {'id', 'type', 'group', 'created_at', 'read', 'payload'}
    assert bea.get(f'{NOTIFICATIONS}/unread-count').json() == {'unread_count': 1}
    assert notices(ana)['items'] == []
    anonymous = client_factory()
    for call in (lambda: anonymous.get(NOTIFICATIONS), lambda: anonymous.get(f'{NOTIFICATIONS}/unread-count'),
                 lambda: anonymous.post(f'{NOTIFICATIONS}/read', json={'all': True})):
        assert call().status_code == 401


def test_an_acceptance_notifies_the_sender(client_factory, outbox):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    request_id = send(ana, 'bea').json()['id']
    assert [n['type'] for n in notices(bea)['items']] == ['friend_request_received']
    assert accept(bea, request_id).status_code == 200
    page = notices(ana)
    assert [(n['type'], n['group'], n['payload'], n['read']) for n in page['items']] == [
        ('friend_request_accepted', 'social', {'handle': 'bea'}, False)]
    assert page['unread_count'] == 1
    assert [n['type'] for n in notices(bea)['items']] == ['friend_request_received']


def test_notifications_are_marked_read(client_factory, outbox, engine):
    ana = named(client_factory, outbox, 'ana')
    bea = named(client_factory, outbox, 'bea')
    mine = add_notifications(engine, 'ana', 3)
    theirs = add_notifications(engine, 'bea', 1)
    assert notices(ana)['unread_count'] == 3
    assert mark(ana, {'ids': [mine[0]]}).json() == {'unread_count': 2}
    assert mark(ana, {'ids': [mine[0]]}).json() == {'unread_count': 2}
    mixed = mark(ana, {'ids': [mine[1], theirs[0]]})
    assert mixed.status_code == 404 and notices(ana)['unread_count'] == 2
    assert mark(ana, {'ids': ['not-an-id']}).status_code == 404
    assert mark(ana, {'all': True}).json() == {'unread_count': 0}
    assert all(n['read'] for n in notices(ana)['items'])
    assert mark(ana, {'ids': theirs}).status_code == 404 and notices(bea)['unread_count'] == 1
    for body in ({'ids': mine, 'all': True}, {}, {'ids': []}, {'ids': mine * 20}, {'all': False}, {'ids': [1]}):
        result = mark(ana, body)
        assert result.status_code == 422 and result.json() == {'error': {'code': 'invalid_request'}}, body
    assert notices(bea)['unread_count'] == 1


def test_notifications_are_paged_newest_first(client_factory, outbox, engine):
    ana = named(client_factory, outbox, 'ana')
    ids = add_notifications(engine, 'ana', 25)
    first = ana.get(NOTIFICATIONS).json()
    assert [n['id'] for n in first['items']] == ids[::-1][:20] and first['next_cursor'] and first['unread_count'] == 25
    second = ana.get(NOTIFICATIONS, params={'cursor': first['next_cursor']}).json()
    assert [n['id'] for n in second['items']] == ids[::-1][20:] and second['next_cursor'] is None
    assert len(ana.get(NOTIFICATIONS, params={'limit': 50}).json()['items']) == 25
    small = ana.get(NOTIFICATIONS, params={'limit': 10}).json()
    assert len(small['items']) == 10
    for params in ({'limit': 0}, {'limit': 51}, {'limit': 'x'}, {'cursor': 'garbage'}):
        result = ana.get(NOTIFICATIONS, params=params)
        assert result.status_code == 422 and result.json() == {'error': {'code': 'invalid_request'}}, params


REPORTS = '/api/community/reports'


def report(client, handle, reason='harassment', note=None):
    body = {'handle': handle, 'reason': reason}
    if note is not None:
        body['note'] = note
    return client.post(REPORTS, json=body, headers=headers(client))


def stored_reports(engine):
    with Session(engine) as db:
        return db.scalars(select(CommunityReport).order_by(CommunityReport.created_at)).all()


def audit_events(engine, event):
    with Session(engine) as db:
        return db.scalars(select(CommunityAuditEvent).where(CommunityAuditEvent.event == event)).all()


def pseudonym(engine, handle):
    with Session(engine) as db:
        return db.scalar(select(CommunityProfile.pseudonym).where(CommunityProfile.handle == handle))


def test_a_report_is_filed(client_factory, outbox, engine):
    ana, _ = named(client_factory, outbox, 'ana'), named(client_factory, outbox, 'bea')
    result = report(ana, 'bea', 'harassment', 'Mensajes ofensivos')
    assert result.status_code == 201 and set(result.json()) == {'id'}
    assert uuid.UUID(result.json()['id'])
    [stored] = stored_reports(engine)
    assert str(stored.id) == result.json()['id'] and stored.reason == 'harassment' and stored.note == 'Mensajes ofensivos'
    assert report(ana, 'BEA', 'other').status_code == 409


def test_a_report_is_filed_even_when_a_block_exists_in_either_direction(client_factory, outbox, engine):
    ana, bea, cris, dan = (named(client_factory, outbox, h) for h in ('ana', 'bea', 'cris', 'dan'))
    assert block(ana, 'bea').status_code == 204
    assert report(ana, 'bea', 'harassment').status_code == 201
    assert block(dan, 'cris').status_code == 204
    assert report(cris, 'dan', 'spam').status_code == 201
    unknown = report(ana, 'nadie', 'spam')
    assert unknown.status_code == 404 and unknown.json() == {'error': {'code': 'not_found'}}
    assert [r.reported_handle for r in stored_reports(engine)] == ['bea', 'dan']
    assert blocked_handles(ana) == ['bea'] and blocked_handles(dan) == ['cris']


def test_a_report_is_filed_with_a_block_in_either_direction(client_factory, outbox, engine):
    ana, bea = named(client_factory, outbox, 'ana'), named(client_factory, outbox, 'bea')
    assert block(ana, 'bea').status_code == 204
    first = report(ana, 'bea', 'harassment')
    assert first.status_code == 201
    assert unblock(ana, 'bea').status_code == 204
    assert block(bea, 'ana').status_code == 204
    second = report(bea, 'ana', 'spam')
    assert second.status_code == 201
    stored = stored_reports(engine)
    assert [(str(r.id), r.reported_handle, r.state) for r in stored] == [
        (first.json()['id'], 'bea', 'open'), (second.json()['id'], 'ana', 'open')]
    assert [r.snapshot for r in stored] == [None, None]
    assert len(audit_events(engine, 'report_created')) == 2
    assert notices(ana)['items'] == [] and notices(bea)['items'] == []


def test_a_report_is_stored_open_with_a_snapshot_and_audit(client_factory, outbox, engine):
    ana, bea, cris = (named(client_factory, outbox, h) for h in ('ana', 'bea', 'cris'))
    share(bea, 'Bea', display_name='friends')
    befriend(ana, bea, 'bea')
    seen = lookup(ana, 'bea').json()
    assert seen['display_name'] == 'Bea'
    visibility = bea.get(PROFILE).json()['visibility']
    assert report(ana, 'bea', 'spam').status_code == 201
    [stored] = stored_reports(engine)
    assert stored.state == 'open' and stored.reported_handle == 'bea' and stored.note is None
    assert stored.snapshot == seen and stored.operator_emailed is True
    [event] = audit_events(engine, 'report_created')
    assert (event.actor, event.target) == (pseudonym(engine, 'ana'), pseudonym(engine, 'bea')) and event.at is not None
    assert len(event.actor) == len(event.target) == 32
    dump = ' '.join(str(getattr(event, c.name)) for c in CommunityAuditEvent.__table__.columns if c.name != 'id').lower()
    assert 'bea' not in dump.replace(event.target, '').replace(event.actor, '') and 'example.com' not in dump
    assert handles(ana) == ['bea'] and handles(bea) == ['ana'] and bea.get(PROFILE).json()['visibility'] == visibility
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(CommunityBlock)) == 0
    # A reporter who sees nothing of the member leaves a null snapshot.
    assert report(cris, 'bea', 'spam').status_code == 201
    assert stored_reports(engine)[-1].snapshot is None


def test_an_invalid_report_is_rejected(client_factory, outbox, engine):
    ana, _ = named(client_factory, outbox, 'ana'), named(client_factory, outbox, 'bea')
    bad_reason = report(ana, 'bea', 'rude')
    assert bad_reason.status_code == 422 and bad_reason.json() == {
        'error': {'code': 'invalid_report', 'fields': [{'field': 'reason', 'code': 'invalid_value'}]}}
    long_note = report(ana, 'bea', 'spam', 'x' * 501)
    assert long_note.status_code == 422 and long_note.json() == {
        'error': {'code': 'invalid_report', 'fields': [{'field': 'note', 'code': 'too_long'}]}}
    missing = ana.post(REPORTS, json={'handle': 'bea'}, headers=headers(ana))
    assert missing.status_code == 422 and missing.json()['error']['fields'] == [{'field': 'reason', 'code': 'invalid_value'}]
    malformed = ana.post(REPORTS, json={'reason': 'spam'}, headers=headers(ana))
    assert malformed.status_code == 422 and malformed.json() == {'error': {'code': 'invalid_request'}}
    own = report(ana, 'ana', 'spam')
    assert own.status_code == 422 and own.json() == {'error': {'code': 'self_report'}}
    unknown = report(ana, 'nadie', 'spam')
    assert unknown.status_code == 404 and unknown.json() == {'error': {'code': 'not_found'}}
    assert stored_reports(engine) == [] and audit_events(engine, 'report_created') == []
    assert report(ana, 'bea', 'spam', ' ' + 'x' * 500 + ' ').status_code == 201


def test_reports_are_limited_per_day_and_per_target(client_factory, outbox, engine, fake_clock):
    ana, cris = named(client_factory, outbox, 'ana'), named(client_factory, outbox, 'cris')
    for handle in ('bea', 'dan', 'eva', 'fer', 'gus', 'hal'):
        named(client_factory, outbox, handle)
    for handle in ('bea', 'dan', 'eva', 'fer', 'gus'):
        assert report(ana, handle, 'spam').status_code == 201
        fake_clock.advance(timedelta(hours=1))
    sixth = report(ana, 'hal', 'spam')
    assert sixth.status_code == 429
    assert sixth.json() == {'error': {'code': 'rate_limited', 'scope': 'daily', 'retry_after_s': 19 * 3600}}
    assert len(stored_reports(engine)) == 5
    # A report older than 24 hours no longer counts.
    with Session(engine) as db:
        oldest = db.scalars(select(CommunityReport).order_by(CommunityReport.created_at)).first()
        oldest.created_at = fake_clock.value - timedelta(hours=24, seconds=1)
        db.commit()
    assert report(ana, 'hal', 'spam').status_code == 201
    first = report(cris, 'bea', 'spam')
    assert first.status_code == 201
    again = report(cris, 'bea', 'other')
    assert again.status_code == 409 and again.json() == {'error': {'code': 'report_open', 'id': first.json()['id']}}


def test_a_report_is_never_announced_or_acted_on(client_factory, outbox, engine):
    ana, bea = named(client_factory, outbox, 'ana'), named(client_factory, outbox, 'bea')
    share(bea, 'Bea', display_name='friends')
    befriend(ana, bea, 'bea')
    before = (handles(ana), handles(bea), bea.get(PROFILE).json()['visibility'], notices(bea), notices(ana))
    assert report(ana, 'bea', 'harassment', 'Nota').status_code == 201
    with Session(engine) as db:
        db.execute(CommunityReport.__table__.update().values(state='actioned'))
        db.commit()
    assert (handles(ana), handles(bea), bea.get(PROFILE).json()['visibility'], notices(bea), notices(ana)) == before
    for client in (ana, bea):
        assert not [n for n in notices(client)['items'] if 'report' in n['type']]
    paths = {p: set(m) for p, m in app.openapi()['paths'].items() if 'report' in p}
    assert paths == {REPORTS: {'post'}}
    for path in (REPORTS, f'{REPORTS}/{stored_reports(engine)[0].id}'):
        assert ana.get(path).status_code in (404, 405)
        assert ana.put(path, json={}, headers=headers(ana)).status_code in (404, 405)
        assert ana.delete(path, headers=headers(ana)).status_code in (404, 405)


def test_a_report_is_deleted_after_12_months(client_factory, outbox, engine, fake_clock):
    fake_clock.value = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    ana, _ = named(client_factory, outbox, 'ana'), named(client_factory, outbox, 'bea')
    assert report(ana, 'bea', 'spam', 'Nota').status_code == 201
    for moment, expected in ((datetime(2027, 1, 15, 11, 0, tzinfo=timezone.utc), 1),
                             (datetime(2027, 1, 15, 13, 0, tzinfo=timezone.utc), 0)):
        fake_clock.value = moment
        with Session(engine) as db:
            report_rules.sweep(db)
            db.commit()
            assert db.scalar(select(func.count()).select_from(CommunityReport)) == expected
    assert report_rules.months_ago(datetime(2028, 2, 29, 12, 0, tzinfo=timezone.utc), 12).day == 28


def test_blocks_are_audited(client_factory, outbox, engine):
    ana = member(client_factory, outbox, 'ana@example.com')
    named(client_factory, outbox, 'bea')
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(CommunityProfile).where(CommunityProfile.handle.is_(None))) == 0
    assert block(ana, 'bea').status_code == 204 and block(ana, 'bea').status_code == 204
    assert unblock(ana, 'bea').status_code == 204
    with Session(engine) as db:
        mine = db.scalar(select(CommunityProfile.pseudonym).where(CommunityProfile.handle.is_(None)))
    theirs = pseudonym(engine, 'bea')
    [created], [removed] = audit_events(engine, 'block_created'), audit_events(engine, 'block_removed')
    for event in (created, removed):
        assert (event.actor, event.target) == (mine, theirs) and len(mine) == len(theirs) == 32 and event.at is not None
        dump = ' '.join(str(getattr(event, c.name)) for c in CommunityAuditEvent.__table__.columns if c.name != 'id').lower()
        assert 'bea' not in dump.replace(theirs, '') and 'example.com' not in dump


def free_port():
    import socket
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def test_the_operator_receives_the_report(client_factory, outbox, engine, monkeypatch):
    monkeypatch.setenv('FITOS_OPERATOR_EMAIL', 'ops@example.test')
    ana, bea = named(client_factory, outbox, 'ana'), named(client_factory, outbox, 'bea')
    share(bea, 'Bea', display_name='friends')
    befriend(ana, bea, 'bea')
    result = report(ana, 'bea', 'impersonation', 'Usa mi foto')
    assert result.status_code == 201
    [(recipient, subject, body)] = outbox.operator_messages
    [stored] = stored_reports(engine)
    assert recipient == 'ops@example.test' and subject.startswith('[FitOS] Nuevo reporte') and str(stored.id) in subject
    assert stored.operator_emailed is True
    for text in (str(stored.id), 'impersonation', 'Usa mi foto', 'ana', 'bea', 'Bea', stored.created_at.strftime('%Y-%m-%d')):
        assert text in body


def test_the_operator_address_has_a_local_default(client_factory, outbox, monkeypatch):
    from aiosmtpd.controller import Controller
    monkeypatch.delenv('FITOS_OPERATOR_EMAIL', raising=False)

    class Handler:
        envelopes = []

        async def handle_DATA(self, server, session, envelope):
            self.envelopes.append(envelope)
            return '250 OK'
    ana, _ = named(client_factory, outbox, 'ana'), named(client_factory, outbox, 'bea')
    port = free_port()
    controller = Controller(Handler(), hostname='127.0.0.1', port=port)
    controller.start()
    app.dependency_overrides[get_mailer] = lambda: SmtpMailer('127.0.0.1', port)
    try:
        assert report(ana, 'bea', 'spam').status_code == 201
    finally:
        controller.stop()
    [envelope] = Handler.envelopes
    assert envelope.rcpt_tos == ['operator@fitos.local'] and b'Subject: [FitOS] Nuevo reporte' in envelope.content


def test_a_failed_email_does_not_lose_the_report(client_factory, outbox, engine):
    ana, _ = named(client_factory, outbox, 'ana'), named(client_factory, outbox, 'bea')
    port = free_port()
    app.dependency_overrides[get_mailer] = lambda: SmtpMailer('127.0.0.1', port)
    result = report(ana, 'bea', 'harassment', 'Nota')
    assert result.status_code == 201
    [stored] = stored_reports(engine)
    assert str(stored.id) == result.json()['id'] and stored.operator_emailed is False
    assert len(audit_events(engine, 'report_created')) == 1


def test_social_events_send_no_email(client_factory, outbox):
    ana, bea, cris = (named(client_factory, outbox, h) for h in ('ana', 'bea', 'cris'))
    before = (list(outbox.messages), list(outbox.operator_messages))
    request_id = send(ana, 'bea').json()['id']
    assert accept(bea, request_id).status_code == 200
    declined = send(cris, 'bea').json()['id']
    assert decline(bea, declined).status_code == 204
    cancelled = send(cris, 'ana').json()['id']
    assert cris.delete(f'{REQUESTS}/{cancelled}', headers=headers(cris)).status_code == 204
    assert ana.delete(f'{FRIENDS}/bea', headers=headers(ana)).status_code == 204
    assert block(ana, 'cris').status_code == 204
    assert (outbox.messages, outbox.operator_messages) == before


def build_purge_world(client_factory, outbox, engine):
    clients = {h: named(client_factory, outbox, h) for h in ('ana', 'bea', 'cris', 'dan', 'eve', 'fay', 'gus')}
    ana = clients['ana']
    share(ana, 'Ana', display_name='friends')
    befriend(ana, clients['bea'], 'bea')
    befriend(clients['cris'], ana, 'ana')
    assert send(clients['dan'], 'ana').status_code == 201
    assert send(ana, 'eve').status_code == 201
    assert block(ana, 'fay').status_code == 204
    assert block(clients['gus'], 'ana').status_code == 204
    return clients


def test_the_purge_removes_the_community_data(client_factory, outbox, engine):
    clients = build_purge_world(client_factory, outbox, engine)
    ana_id = member_id(engine, 'ana')
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Notification).where(
            (Notification.member_id == ana_id) | (Notification.actor_id == ana_id))) >= 3
        purge_member_community(db, ana_id)
        db.commit()
    with Session(engine) as db:
        for model, columns in ((CommunityProfile, ('member_id',)), (FriendRequest, ('sender_id', 'recipient_id')),
                               (Friendship, ('member_low_id', 'member_high_id')),
                               (CommunityBlock, ('blocker_id', 'blocked_id')),
                               (Notification, ('member_id', 'actor_id'))):
            for column in columns:
                assert db.scalar(select(func.count()).select_from(model).where(getattr(model, column) == ana_id)) == 0
    assert 'ana' not in handles(clients['bea']) and 'ana' not in handles(clients['cris'])
    assert put_handle(clients['dan'], 'ana').status_code == 200


def test_the_purge_anonymizes_the_reports(client_factory, outbox, engine):
    ana, bea, cris = (named(client_factory, outbox, h) for h in ('ana', 'bea', 'cris'))
    assert report(ana, 'bea', 'harassment', 'Nota de ana').status_code == 201
    assert report(cris, 'ana', 'spam', 'Nota de cris').status_code == 201
    events = len(audit_events(engine, 'report_created'))
    with Session(engine) as db:
        purge_member_community(db, member_id(engine, 'ana'))
        db.commit()
    rows = stored_reports(engine)
    assert sorted(r.reason for r in rows) == ['harassment', 'spam'] and len(rows) == 2
    for row in rows:
        assert (row.reporter_id, row.reported_id, row.reported_handle, row.snapshot, row.note) == (None,) * 5
        assert row.state == 'open' and row.created_at is not None and row.id is not None
    assert len(audit_events(engine, 'report_created')) == events == 2


def test_the_purge_leaves_others_untouched(client_factory, outbox, engine):
    ana, bea, cris = (named(client_factory, outbox, h) for h in ('ana', 'bea', 'cris'))
    dan = named(client_factory, outbox, 'dan')
    share(bea, 'Bea', display_name='friends')
    befriend(bea, cris, 'cris')
    befriend(dan, bea, 'bea')
    assert block(cris, 'dan').status_code == 204
    befriend(ana, bea, 'bea')
    with Session(engine) as db:
        ana_id = member_id(engine, 'ana')
        bea_id = member_id(engine, 'bea')
        unrelated = db.scalar(select(func.count()).select_from(Notification).where(
            Notification.member_id == bea_id, (Notification.actor_id != ana_id) | Notification.actor_id.is_(None)))
        assert unrelated >= 1
        purge_member_community(db, ana_id)
        db.commit()
        assert db.scalar(select(func.count()).select_from(Notification).where(Notification.member_id == bea_id)) == unrelated
    assert sorted(handles(bea)) == ['cris', 'dan'] and handles(cris) == ['bea']
    assert blocked_handles(cris) == ['dan']
    assert lookup(cris, 'bea').status_code == 200 and bea.get(PROFILE).json()['visibility']['display_name'] == 'friends'
