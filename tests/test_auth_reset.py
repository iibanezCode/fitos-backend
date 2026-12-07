def setup_member(client, outbox):
    client.post('/api/auth/register', json={'email':'a@example.com','password':'long password'})
    client.post('/api/auth/verify', json={'token':outbox.messages[-1][2]})

def forgot(client, email='a@example.com'):
    return client.post('/api/auth/password/forgot', json={'email':email})

def test_aut_013_forgot_password_answers_the_same(client, outbox):
    setup_member(client, outbox); a = forgot(client); b = forgot(client, 'unknown@example.com')
    assert a.status_code == b.status_code == 202 and a.json() == b.json()

def test_aut_014_reset_sets_password_and_revokes_every_session(client, outbox):
    setup_member(client, outbox)
    client.post('/api/auth/login', json={'email':'a@example.com','password':'long password'})
    first = client.cookies['fitos_session']; csrf = client.cookies['fitos_csrf']
    client.post('/api/auth/login', headers={'X-CSRF-Token':csrf}, json={'email':'a@example.com','password':'long password'})
    second = client.cookies['fitos_session']; csrf = client.cookies['fitos_csrf']
    client.post('/api/auth/password/forgot', headers={'X-CSRF-Token':csrf}, json={'email':'a@example.com'})
    token = outbox.messages[-1][2]
    assert client.post('/api/auth/password/reset', headers={'X-CSRF-Token':csrf}, json={'token':token,'password':'new long password'}).status_code == 200
    for value in (first, second):
        client.cookies.set('fitos_session', value, domain='testserver.local', path='/')
        assert client.get('/api/auth/me').status_code == 401
    client.cookies.clear()
    assert client.post('/api/auth/login', json={'email':'a@example.com','password':'long password'}).status_code == 401
    assert client.post('/api/auth/login', json={'email':'a@example.com','password':'new long password'}).status_code == 200

def test_aut_015_used_reset_link_is_rejected(client, outbox):
    setup_member(client, outbox); forgot(client); token = outbox.messages[-1][2]
    data = {'token':token,'password':'new long password'}
    assert client.post('/api/auth/password/reset', json=data).status_code == 200
    assert client.post('/api/auth/password/reset', json=data).status_code == 410

def test_forgot_password_never_answers_429(client, outbox):
    setup_member(client, outbox)
    assert all(forgot(client).status_code == 202 for _ in range(7))

def test_reset_with_short_password_is_422_and_keeps_the_token(client, outbox):
    setup_member(client, outbox); forgot(client); token = outbox.messages[-1][2]
    assert client.post('/api/auth/password/reset', json={'token':token,'password':'short'}).status_code == 422
    assert client.post('/api/auth/password/reset', json={'token':token,'password':'new long password'}).status_code == 200
