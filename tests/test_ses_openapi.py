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


def test_openapi_describes_finish_and_last_time():
    paths = app.openapi()['paths']
    assert {'201', '404', '409', '422'} <= set(paths['/api/sessions/draft/finish']['post']['responses'])
    assert {'200', '204'} <= set(paths['/api/exercises/{exercise_id}/last-time']['get']['responses'])
