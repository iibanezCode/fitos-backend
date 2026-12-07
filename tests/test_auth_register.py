from sqlalchemy.orm import Session
from app.models import Member

def test_aut_001_new_email_gets_check_email_and_one_mail(client):
    import socket
    from aiosmtpd.controller import Controller
    from app.main import app
    from app.mail import SmtpMailer, get_mailer
    class Handler:
        messages = []
        async def handle_DATA(self, server, session, envelope):
            self.messages.append(envelope.content)
            return '250 OK'
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    handler = Handler(); controller = Controller(handler, hostname='127.0.0.1', port=port)
    controller.start()
    app.dependency_overrides[get_mailer] = lambda: SmtpMailer('127.0.0.1', port)
    try:
        r = client.post('/api/auth/register', json={'email':'User@Example.com','password':'long password'})
        assert r.status_code == 202 and r.json() == {'status':'check_email'}
        assert len(handler.messages) == 1 and b'/verify-email?token=' in handler.messages[0]
    finally:
        app.dependency_overrides.pop(get_mailer, None)
        controller.stop()

def test_aut_002_existing_email_gets_identical_response(client, outbox, engine):
    data = {'email':'user@example.com','password':'long password'}
    a = client.post('/api/auth/register', json=data); b = client.post('/api/auth/register', json=data)
    assert (a.status_code,a.json()) == (b.status_code,b.json()) and len(outbox.messages) == 1
    with Session(engine) as db: assert db.query(Member).count() == 1

def test_aut_003_short_password_is_rejected(client, outbox, engine):
    r = client.post('/api/auth/register', json={'email':'a@example.com','password':'12345678901'})
    assert r.status_code == 422 and r.json()['error']['code'] == 'password_too_short'
    with Session(engine) as db: assert db.query(Member).count() == 0

def test_register_requires_an_allowed_origin(client, outbox, engine):
    r = client.post('/api/auth/register', headers={'Origin':'https://evil.example'}, json={'email':'a','password':'long password'})
    assert r.status_code == 403 and r.json()['error']['code'] == 'csrf_failed'
    with Session(engine) as db: assert db.query(Member).count() == 0

def test_concurrent_duplicate_registration_returns_same_response(client, outbox, monkeypatch):
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.orm import Session as DBSession
    original_flush = DBSession.flush
    def fail_flush(self, *args, **kwargs):
        if self.new:
            raise IntegrityError('insert', {}, Exception('duplicate'))
        return original_flush(self, *args, **kwargs)
    monkeypatch.setattr(DBSession, 'flush', fail_flush)
    r = client.post('/api/auth/register', json={'email':'race@example.com', 'password':'long password'})
    assert r.status_code == 202 and r.json() == {'status':'check_email'} and not outbox.messages
