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


def test_openapi_describes_new_records_in_the_finish_summary():
    schemas = app.openapi()['components']['schemas']
    assert 'new_records' in schemas['SummaryResponse']['properties']
    assert set(schemas['NewRecord']['properties']) == {'exercise_id', 'name', 'weight_kg', 'reps'}


def test_openapi_describes_the_free_session_shapes():
    paths = app.openapi()['paths']
    assert '422' in paths['/api/sessions/draft']['post']['responses']
    assert '422' in paths['/api/sessions/draft']['put']['responses']
    schemas = app.openapi()['components']['schemas']
    assert {'routine_id', 'routine_name', 'free'} <= set(schemas['DraftResponse']['properties'])
    assert {'name'} <= set(schemas['StartDraft']['properties']) and {'name'} <= set(schemas['SaveDraft']['properties'])


def test_openapi_describes_the_cardio_session_route():
    document = app.openapi()
    route = document['paths']['/api/sessions/cardio']['post']
    assert {'201', '422'} <= set(route['responses'])
    schemas = document['components']['schemas']
    assert {'session', 'summary'} == set(schemas['CardioEnvelope']['properties'])
    assert {'kind', 'duration_s', 'distance_km', 'entries', 'pace_s_per_km'} == set(schemas['CardioSummary']['properties'])
