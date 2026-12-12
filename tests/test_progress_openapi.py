from app.main import app


def test_openapi_describes_the_progress_routes():
    paths = app.openapi()['paths']
    assert '200' in paths['/api/progress/week']['get']['responses']
    assert '200' in paths['/api/sessions/today']['get']['responses']


def test_openapi_describes_the_measurement_routes():
    paths = app.openapi()['paths']
    assert set(paths['/api/measurements']) == {'get', 'post'}
    assert set(paths['/api/measurements/{measurement_id}']) == {'put', 'delete'}
    assert '200' in paths['/api/measurements']['get']['responses']
    assert '200' in paths['/api/progress/body']['get']['responses']
    for verb, route, codes in (('post', '/api/measurements', {'201', '409', '422'}),
                               ('put', '/api/measurements/{measurement_id}', {'200', '404', '409', '422'}),
                               ('delete', '/api/measurements/{measurement_id}', {'204', '404'})):
        assert codes <= set(paths[route][verb]['responses']), (verb, route)
    for verb, route in (('post', '/api/measurements'), ('put', '/api/measurements/{measurement_id}')):
        assert paths[route][verb]['requestBody']['required'] is True
    assert 'from' in app.openapi()['components']['schemas']['BodyProgress']['properties']


def test_openapi_describes_the_training_routes():
    paths = app.openapi()['paths']
    assert set(paths['/api/training/target']) == {'get', 'put'}
    assert '200' in paths['/api/training/target']['get']['responses']
    assert {'200', '422'} <= set(paths['/api/training/target']['put']['responses'])
    assert paths['/api/training/target']['put']['requestBody']['required'] is True
    assert '200' in paths['/api/progress/training']['get']['responses']


def test_openapi_describes_the_records_routes():
    paths = app.openapi()['paths']
    for route in ('/api/progress/records', '/api/progress/exercises', '/api/progress/volume'):
        assert '200' in paths[route]['get']['responses'], route
    assert {'200', '404'} <= set(paths['/api/progress/exercises/{exercise_id}']['get']['responses'])
    schemas = app.openapi()['components']['schemas']
    assert set(schemas['RecordsResponse']['properties']) == {'exercises', 'best_session', 'longest_streak_weeks'}


def test_openapi_describes_the_cardio_progress_route():
    paths = app.openapi()['paths']
    assert '200' in paths['/api/progress/cardio']['get']['responses']
    assert set(app.openapi()['components']['schemas']['CardioProgress']['properties']) == {
        'weeks', 'sessions', 'duration_s', 'distance_km'}


def test_openapi_describes_the_goal_routes():
    paths = app.openapi()['paths']
    assert set(paths['/api/body/goal']) == {'put', 'delete'}
    assert {'200', '409', '422'} <= set(paths['/api/body/goal']['put']['responses'])
    assert paths['/api/body/goal']['put']['requestBody']['required'] is True
    assert '204' in paths['/api/body/goal']['delete']['responses']
    schemas = app.openapi()['components']['schemas']
    assert 'goal' in schemas['BodyProgress']['properties']
    assert set(schemas['BodyGoalSummary']['properties']) == {
        'weight_kg', 'start_kg', 'set_on', 'remaining_kg', 'progress', 'reached'}
    assert set(schemas['Goal']['properties']) == {'weight_kg', 'start_kg', 'set_on'}
