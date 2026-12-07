from datetime import timedelta
from sqlalchemy.orm import Session
from app.models import Member

def register(client, outbox):
    client.post('/api/auth/register', json={'email':'a@example.com','password':'long password'})
    return outbox.messages[-1][2]

def test_aut_004_valid_link_verifies_the_account(client, outbox, engine):
    token = register(client, outbox)
    r = client.post('/api/auth/verify', json={'token':token})
    assert r.status_code == 200 and r.json() == {'status':'verified'}
    with Session(engine) as db: assert db.query(Member).one().email_verified_at is not None

def test_aut_005_expired_or_used_link_is_410(client, outbox, fake_clock):
    token = register(client, outbox)
    assert client.post('/api/auth/verify', json={'token':token}).status_code == 200
    assert client.post('/api/auth/verify', json={'token':token}).status_code == 410
    client.post('/api/auth/register', json={'email':'b@example.com','password':'long password'})
    token = outbox.messages[-1][2]; fake_clock.advance(timedelta(hours=24))
    r = client.post('/api/auth/verify', json={'token':token})
    assert r.status_code == 410 and r.json()['error']['code'] == 'token_expired_or_used'

def test_aut_006_resend_is_limited_by_cooldown(client, outbox):
    assert client.post('/api/auth/verify/resend', json={'email':'a@example.com'}).status_code == 202
    r = client.post('/api/auth/verify/resend', json={'email':'a@example.com'})
    assert r.status_code == 429 and r.json()['error'] == {'code':'resend_cooldown','retry_after_s':60}

def test_resend_for_unknown_email_answers_202(client, outbox):
    assert client.post('/api/auth/verify/resend', json={'email':'unknown@example.com'}).status_code == 202
    assert not outbox.messages

def test_new_verification_token_invalidates_previous_token(client, outbox):
    old = register(client, outbox)
    assert client.post('/api/auth/verify/resend', json={'email':'a@example.com'}).status_code == 202
    new = outbox.messages[-1][2]
    assert client.post('/api/auth/verify', json={'token':old}).status_code == 410
    assert client.post('/api/auth/verify', json={'token':new}).status_code == 200
