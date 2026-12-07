import pytest
from tests.test_auth_session import setup_member, login


def signed_in(client, outbox):
    setup_member(client, outbox)
    assert login(client).status_code == 200


def profile(client, **changes):
    return client.put('/api/me/profile', json={
        'display_name': 'Igor', 'timezone': 'Europe/Madrid', 'units': 'kg', **changes,
    }, headers={'X-CSRF-Token': client.cookies['fitos_csrf']})


def test_acc_001_saving_the_display_name_completes_onboarding(client, outbox):
    signed_in(client, outbox)
    assert client.get('/api/auth/me').json()['onboarded'] is False
    assert profile(client, display_name='  Igor  ').status_code == 200
    assert client.get('/api/auth/me').json()['onboarded'] is True
    assert client.get('/api/me/profile').json()['display_name'] == 'Igor'


def test_acc_002_blank_display_name_is_rejected(client, outbox):
    signed_in(client, outbox)
    result = profile(client, display_name='  ')
    assert result.status_code == 422 and result.json()['error']['code'] == 'blank_display_name'
    assert client.get('/api/auth/me').json()['onboarded'] is False


def test_acc_004_new_profiles_get_defaults(client, outbox):
    signed_in(client, outbox)
    assert client.get('/api/me/profile').json() == {
        'display_name': None, 'timezone': 'Europe/Madrid', 'units': 'kg', 'locale': 'es-ES', 'theme': 'light',
    }
    assert profile(client).status_code == 200
    saved = client.get('/api/me/profile').json()
    assert (saved['units'], saved['locale'], saved['theme']) == ('kg', 'es-ES', 'light')


def test_acc_005_member_updates_profile(client, outbox):
    signed_in(client, outbox)
    assert profile(client).status_code == 200
    result = profile(client, display_name='Ada', timezone='America/New_York', units='lb')
    assert result.status_code == 200
    saved = client.get('/api/me/profile').json()
    assert saved == result.json()
    assert (saved['display_name'], saved['timezone'], saved['units']) == ('Ada', 'America/New_York', 'lb')


def test_acc_006_unknown_timezone_is_rejected(client, outbox):
    signed_in(client, outbox)
    before = client.get('/api/me/profile').json()
    result = profile(client, timezone='Mars/Olympus')
    assert result.status_code == 422 and result.json()['error']['code'] == 'invalid_timezone'
    assert client.get('/api/me/profile').json() == before


def test_acc_009_theme_choice_is_kept(client, outbox):
    signed_in(client, outbox)
    result = client.put('/api/me/preferences', json={'theme': 'dark'}, headers={'X-CSRF-Token': client.cookies['fitos_csrf']})
    assert result.status_code == 200
    assert client.get('/api/auth/me').json()['onboarded'] is False
    assert login(client).status_code == 200
    assert client.get('/api/me/profile').json()['theme'] == 'dark'


def test_profile_write_needs_the_csrf_header(client, outbox):
    signed_in(client, outbox)
    data = {'display_name': 'Igor', 'timezone': 'Europe/Madrid', 'units': 'kg'}
    assert client.put('/api/me/profile', json=data).status_code == 403
    assert client.put('/api/me/profile', json=data, headers={'X-CSRF-Token': 'wrong'}).status_code == 403
    assert profile(client).status_code == 200


def test_profile_read_needs_authentication(client):
    assert client.get('/api/me/profile').status_code == 401


def test_profile_read_is_not_blocked_by_csrf(client):
    assert client.get('/api/me/profile', headers={'Origin': 'https://foreign.example'}).status_code == 401


@pytest.mark.parametrize('changes', [
    {'display_name': 'x' * 256}, {'units': 'stone'}, {'timezone': '../Europe/Madrid'},
])
def test_invalid_profile_leaves_values_unchanged(client, outbox, changes):
    signed_in(client, outbox)
    before = client.get('/api/me/profile').json()
    assert profile(client, **changes).status_code == 422
    assert client.get('/api/me/profile').json() == before


def test_invalid_theme_leaves_preference_unchanged(client, outbox):
    signed_in(client, outbox)
    assert client.put('/api/me/preferences', json={'theme': 'automatic'}, headers={'X-CSRF-Token': client.cookies['fitos_csrf']}).status_code == 422
    assert client.get('/api/me/profile').json()['theme'] == 'light'
