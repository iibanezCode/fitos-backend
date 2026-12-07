import socket

from sqlalchemy.orm import Session

from app.config import settings
from app.main import app
from app.models import Member


def test_contract_copies_match_the_lock():
    import hashlib
    from pathlib import Path

    import yaml

    root = Path(__file__).resolve().parents[1]
    lock = yaml.safe_load((root / 'contracts.lock').read_text())
    entries = lock['entries']
    assert entries
    for name, entry in entries.items():
        digest = hashlib.sha256((root / 'contracts' / name).read_bytes()).hexdigest()
        assert digest == entry['sha256'], name


def _register_and_verify(client, outbox, email='a@example.com'):
    client.post('/api/auth/register', json={'email': email, 'password': 'long password'})
    client.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})


def _login(client, email='a@example.com', password='long password'):
    return client.post('/api/auth/login', json={'email': email, 'password': password})


def _post_paths():
    paths = set()
    for route in app.routes:
        # Newer FastAPI keeps included routers nested; older versions flatten them.
        branches = route.effective_candidates() if hasattr(route, 'effective_candidates') else [route]
        for branch in branches:
            path = getattr(branch, 'path', None)
            if path and 'POST' in (getattr(branch, 'methods', None) or ()):
                paths.add(path)
    return sorted(path for path in paths if path.startswith('/api/auth'))


def test_every_post_route_requires_an_allowed_origin(client):
    posts = _post_paths()
    assert posts == [
        '/api/auth/login',
        '/api/auth/logout',
        '/api/auth/password/forgot',
        '/api/auth/password/reset',
        '/api/auth/register',
        '/api/auth/verify',
        '/api/auth/verify/resend',
    ]
    for path in posts:
        response = client.post(path, headers={'Origin': 'https://evil.example'}, json={})
        assert response.status_code == 403, path
        assert response.json() == {'error': {'code': 'csrf_failed'}}, path


def test_post_without_origin_accepts_an_allowed_referer(client, outbox, engine):
    allowed = settings.allowed_origins[0]
    client.headers.pop('Origin')
    response = client.post(
        '/api/auth/register',
        headers={'Referer': f'{allowed}/register'},
        json={'email': 'a@example.com', 'password': 'long password'},
    )
    assert response.status_code == 202
    with Session(engine) as db:
        assert db.query(Member).count() == 1


def test_post_without_origin_rejects_a_foreign_referer(client, outbox, engine):
    client.headers.pop('Origin')
    response = client.post(
        '/api/auth/register',
        headers={'Referer': 'https://evil.example/register'},
        json={'email': 'a@example.com', 'password': 'long password'},
    )
    assert response.status_code == 403
    assert response.json()['error']['code'] == 'csrf_failed'
    with Session(engine) as db:
        assert db.query(Member).count() == 0


def test_post_without_origin_or_referer_is_csrf_failed(client, outbox):
    client.headers.pop('Origin')
    response = client.post('/api/auth/register', json={'email': 'a@example.com', 'password': 'long password'})
    assert response.status_code == 403
    assert response.json()['error']['code'] == 'csrf_failed'


def test_foreign_origin_wins_over_an_allowed_referer(client, outbox, engine):
    allowed = settings.allowed_origins[0]
    response = client.post(
        '/api/auth/register',
        headers={'Origin': 'https://evil.example', 'Referer': f'{allowed}/register'},
        json={'email': 'a@example.com', 'password': 'long password'},
    )
    assert response.status_code == 403
    assert response.json()['error']['code'] == 'csrf_failed'
    with Session(engine) as db:
        assert db.query(Member).count() == 0


def test_logout_with_session_rejects_a_mismatched_csrf_header(client, outbox):
    _register_and_verify(client, outbox)
    assert _login(client).status_code == 200
    response = client.post('/api/auth/logout', headers={'X-CSRF-Token': 'not-the-cookie'})
    assert response.status_code == 403
    assert response.json()['error']['code'] == 'csrf_failed'
    assert client.get('/api/auth/me').status_code == 200


def test_logout_with_session_and_without_csrf_cookie_is_csrf_failed(client, outbox):
    _register_and_verify(client, outbox)
    assert _login(client).status_code == 200
    csrf = client.cookies['fitos_csrf']
    client.cookies.delete('fitos_csrf')
    response = client.post('/api/auth/logout', headers={'X-CSRF-Token': csrf})
    assert response.status_code == 403
    assert response.json()['error']['code'] == 'csrf_failed'


def test_reset_email_links_to_the_reset_password_page(client, outbox):
    from aiosmtpd.controller import Controller

    from app.mail import SmtpMailer, get_mailer

    class Handler:
        messages = []

        async def handle_DATA(self, server, session, envelope):
            self.messages.append(envelope.content)
            return '250 OK'

    _register_and_verify(client, outbox)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    handler = Handler()
    controller = Controller(handler, hostname='127.0.0.1', port=port)
    controller.start()
    app.dependency_overrides[get_mailer] = lambda: SmtpMailer('127.0.0.1', port)
    try:
        response = client.post('/api/auth/password/forgot', json={'email': 'a@example.com'})
        assert response.status_code == 202
    finally:
        app.dependency_overrides[get_mailer] = lambda: outbox
        controller.stop()
    assert len(handler.messages) == 1
    assert f'{settings.public_url}/reset-password?token='.encode() in handler.messages[0]


def test_malformed_bodies_are_invalid_request_on_every_post_route(client):
    paths = [
        '/api/auth/register',
        '/api/auth/verify',
        '/api/auth/verify/resend',
        '/api/auth/login',
        '/api/auth/password/forgot',
        '/api/auth/password/reset',
    ]
    for path in paths:
        response = client.post(path, json={})
        assert response.status_code == 422, path
        assert response.json() == {'error': {'code': 'invalid_request'}}, path
        response = client.post(path, content='not json', headers={'Content-Type': 'application/json'})
        assert response.status_code == 422, path
        assert response.json() == {'error': {'code': 'invalid_request'}}, path
