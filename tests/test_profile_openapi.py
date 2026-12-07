def test_openapi_describes_every_profile_route(client):
    paths = client.get('/api/openapi.json').json()['paths']
    for path, methods in {
        '/api/me/profile': {'get', 'put'},
        '/api/me/preferences': {'put'},
        '/api/me/password': {'post'},
        '/api/me/sessions': {'get'},
        '/api/me/sessions/{session_id}': {'delete'},
    }.items():
        assert methods <= paths[path].keys()
