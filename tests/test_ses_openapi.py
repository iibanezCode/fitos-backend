from app.main import app


def test_openapi_describes_every_draft_route():
    paths = app.openapi()['paths']
    routes = paths['/api/sessions/draft']
    assert set(routes) == {'get', 'post', 'put', 'delete'}
    for method in ('post', 'put'):
        assert {'404', '409'} <= set(routes[method]['responses'])
    assert '201' in routes['post']['responses']
    assert '204' in routes['get']['responses']
    assert '204' in routes['delete']['responses']
    assert '/api/sessions/draft/finish' not in paths
    assert not any('last-time' in path for path in paths)
