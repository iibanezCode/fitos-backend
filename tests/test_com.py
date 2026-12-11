from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import flag_from_env, settings
from app.main import app
from app.models import CommunityAuditEvent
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
