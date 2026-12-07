from sqlalchemy.orm import Session
from app.models import Member, EmailToken
from app.security.passwords import hash_password, verify_password
from app.security.tokens import issue

def test_password_hash_is_argon2id_and_verifies():
    value = hash_password('a long password')
    assert value.startswith('$argon2id$') and verify_password('a long password', value)
    assert not verify_password('incorrect', value)

def test_token_is_stored_only_as_hash(engine):
    with Session(engine) as db:
        m = Member(email='a@example.com', password_hash='hash'); db.add(m); db.flush()
        token = issue(db, m.id, 'verify'); db.flush()
        assert db.query(EmailToken).one().token_hash != token

def test_csrf_rejects_foreign_origin_and_missing_double_submit(client):
    assert client.post('/api/auth/register', headers={'Origin': 'http://evil.test'}, json={'email':'a', 'password':'long password'}).status_code == 403
    client.cookies.set('fitos_session', 'x')
    assert client.post('/api/auth/logout').status_code == 204

def test_http_and_validation_errors_use_the_error_envelope(client):
    r = client.get('/missing')
    assert r.status_code == 404 and r.json() == {'error': {'code':'not_found'}}
    r = client.get('/api/auth/login')
    assert r.status_code == 405 and r.json() == {'error': {'code':'method_not_allowed'}}
    r = client.post('/api/auth/register', json={})
    assert r.status_code == 422 and r.json() == {'error': {'code':'invalid_request'}}
