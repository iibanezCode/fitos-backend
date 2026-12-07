def test_openapi_describes_every_auth_route(client):
    paths = client.get('/api/openapi.json').json()['paths']
    assert {f'/api/auth/{route}' for route in ('register','verify','verify/resend','login','logout','me','password/forgot','password/reset')} <= paths.keys()
