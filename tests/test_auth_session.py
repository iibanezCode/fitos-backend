from datetime import timedelta
from fastapi import Depends
from sqlalchemy.orm import Session
from app.main import app
from app.auth.deps import current_member
from app.models import Session as AuthSession

def setup_member(client, outbox, verify=True):
    client.post('/api/auth/register', json={'email':'a@example.com','password':'long password'})
    if verify: client.post('/api/auth/verify', json={'token':outbox.messages[-1][2]})

def login(client, password='long password', email='a@example.com'):
    return client.post('/api/auth/login', json={'email':email,'password':password})

def test_aut_007_verified_member_signs_in_with_httponly_samesite_lax_cookie(client, outbox):
    setup_member(client, outbox); r = login(client)
    assert r.status_code == 200 and r.json()['member']['email'] == 'a@example.com'
    assert 'HttpOnly' in r.headers['set-cookie'] and 'SameSite=lax' in r.headers['set-cookie']

def test_aut_008_wrong_credentials_are_generic(client, outbox):
    setup_member(client, outbox)
    a = login(client, 'wrong'); b = login(client, 'wrong', 'unknown@example.com')
    assert a.status_code == b.status_code == 401 and a.json() == b.json()

def test_aut_009_unverified_account_gets_403_and_no_session(client, outbox, engine):
    setup_member(client, outbox, False); r = login(client)
    assert r.status_code == 403 and r.json()['error']['code'] == 'email_unverified' and 'fitos_session' not in client.cookies
    with Session(engine) as db: assert db.query(AuthSession).count() == 0

def test_aut_010_sixth_attempt_in_a_minute_is_limited(client, fake_clock):
    for _ in range(5): assert login(client, 'bad').status_code == 401
    assert login(client, 'bad').status_code == 429
    fake_clock.advance(timedelta(seconds=60)); assert login(client, 'bad').status_code == 401

def test_aut_011_sign_out_ends_the_session(client, outbox):
    setup_member(client, outbox); login(client)
    r = client.post('/api/auth/logout', headers={'X-CSRF-Token':client.cookies['fitos_csrf']})
    assert r.status_code == 204 and 'fitos_session' not in client.cookies and client.get('/api/auth/me').status_code == 401

def test_aut_012_authenticated_route_needs_a_session(client):
    @app.get('/throwaway-test')
    def throwaway(member = Depends(current_member)): return {}
    try:
        assert client.get('/api/auth/me').status_code == 401 and client.get('/throwaway-test').status_code == 401
    finally: app.router.routes.pop()

def test_logout_with_session_requires_the_csrf_header(client, outbox):
    setup_member(client, outbox); login(client)
    assert client.post('/api/auth/logout').status_code == 403
    assert client.post('/api/auth/logout', headers={'X-CSRF-Token':client.cookies['fitos_csrf']}).status_code == 204

def test_session_rotates_after_15_minutes_and_keeps_previous_token_for_60s(client, outbox, fake_clock):
    setup_member(client, outbox); login(client); old = client.cookies['fitos_session']
    fake_clock.advance(timedelta(minutes=15)); assert client.get('/api/auth/me').status_code == 200
    assert client.cookies['fitos_session'] != old
    client.cookies.set('fitos_session', old, domain='testserver.local', path='/')
    assert client.get('/api/auth/me').status_code == 200
    fake_clock.advance(timedelta(seconds=60)); assert client.get('/api/auth/me').status_code == 401

def test_session_expires_after_30_days(client, outbox, fake_clock):
    setup_member(client, outbox); login(client); fake_clock.advance(timedelta(days=30))
    assert client.get('/api/auth/me').status_code == 401
