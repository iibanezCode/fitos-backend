from datetime import timedelta
from uuid import uuid4
import pytest
from tests.test_auth_session import setup_member, login
from tests.test_acc_profile import signed_in


def headers(client):
    return {'X-CSRF-Token': client.cookies['fitos_csrf']}


def change_password(client, current='long password', new='a new password'):
    return client.post('/api/me/password', json={'current_password': current, 'new_password': new}, headers=headers(client))


def two_sessions(client_factory, outbox):
    first, second = client_factory(), client_factory()
    signed_in(first, outbox)
    assert login(second).status_code == 200
    return first, second


def test_acc_010_password_change_keeps_current_session_and_revokes_others(client_factory, outbox):
    first, second = two_sessions(client_factory, outbox)
    assert change_password(first).status_code == 204
    assert first.get('/api/auth/me').status_code == 200
    assert second.get('/api/auth/me').status_code == 401
    assert len(first.get('/api/me/sessions').json()) == 1
    assert login(second).status_code == 401
    assert login(second, 'a new password').status_code == 200


def test_acc_011_wrong_current_password_is_refused(client_factory, outbox):
    first, second = two_sessions(client_factory, outbox)
    result = change_password(first, current='wrong password')
    assert result.status_code == 403 and result.json()['error']['code'] == 'wrong_current_password'
    assert first.get('/api/auth/me').status_code == second.get('/api/auth/me').status_code == 200
    assert len(first.get('/api/me/sessions').json()) == 2
    assert login(second, 'a new password').status_code == 401
    assert login(second).status_code == 200


def test_acc_012_member_ends_another_session(client_factory, outbox):
    first, second = two_sessions(client_factory, outbox)
    sessions = first.get('/api/me/sessions').json()
    assert sum(row['current'] for row in sessions) == 1
    other = next(row for row in sessions if not row['current'])
    assert first.delete('/api/me/sessions/' + other['id'], headers=headers(first)).status_code == 204
    assert second.get('/api/auth/me').status_code == 401
    assert first.get('/api/auth/me').status_code == 200
    assert [row['id'] for row in first.get('/api/me/sessions').json()] == [row['id'] for row in sessions if row['current']]


def test_sessions_list_marks_the_current_session(client_factory, outbox, fake_clock):
    first = client_factory()
    signed_in(first, outbox)
    fake_clock.advance(timedelta(seconds=1))
    second = client_factory()
    second.headers['User-Agent'] = 'a' * 300
    assert login(second).status_code == 200
    result = first.get('/api/me/sessions')
    assert result.status_code == 200
    rows = result.json()
    assert len(rows) == 2 and rows[0]['current'] is False and rows[1]['current'] is True
    assert rows[0]['device'] == 'a' * 255
    assert rows[0]['created_at'] > rows[1]['created_at']
    fake_clock.advance(timedelta(days=30) - timedelta(seconds=1))
    assert len(second.get('/api/me/sessions').json()) == 1


def test_ending_another_members_session_is_not_found(client_factory, outbox):
    first, other = client_factory(), client_factory()
    signed_in(first, outbox)
    other.post('/api/auth/register', json={'email': 'b@example.com', 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email='b@example.com').status_code == 200
    session_id = other.get('/api/me/sessions').json()[0]['id']
    assert first.delete('/api/me/sessions/' + session_id, headers=headers(first)).status_code == 404
    assert first.delete('/api/me/sessions/' + str(uuid4()), headers=headers(first)).status_code == 404
    assert other.get('/api/auth/me').status_code == 200


def test_short_password_is_rejected_before_current_password_check(client, outbox):
    signed_in(client, outbox)
    result = change_password(client, current='wrong', new='short')
    assert result.status_code == 422 and result.json()['error']['code'] == 'password_too_short'
    assert login(client).status_code == 200


def test_sessions_list_needs_authentication(client):
    assert client.get('/api/me/sessions').status_code == 401


def test_sessions_read_is_not_blocked_by_csrf(client):
    assert client.get('/api/me/sessions', headers={'Origin': 'https://foreign.example'}).status_code == 401


def test_ending_current_session_clears_cookies(client, outbox, fake_clock):
    signed_in(client, outbox)
    session_id = client.get('/api/me/sessions').json()[0]['id']
    fake_clock.advance(timedelta(minutes=15))
    assert client.delete('/api/me/sessions/' + session_id, headers=headers(client)).status_code == 204
    assert 'fitos_session' not in client.cookies and 'fitos_csrf' not in client.cookies
    assert client.get('/api/auth/me').status_code == 401


@pytest.mark.parametrize('method,path,body', [
    ('PUT', '/api/me/preferences', {'theme': 'dark'}),
    ('POST', '/api/me/password', {'current_password': 'long password', 'new_password': 'a new password'}),
    ('DELETE', '/api/me/sessions/00000000-0000-4000-8000-000000000000', None),
])
def test_security_mutations_require_csrf(client, outbox, method, path, body):
    signed_in(client, outbox)
    assert client.request(method, path, json=body).status_code == 403
    assert client.request(method, path, json=body, headers={**headers(client), 'Origin': 'https://foreign.example'}).status_code == 403
