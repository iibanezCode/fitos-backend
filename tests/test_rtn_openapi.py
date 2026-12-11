from app.main import app


def test_openapi_describes_every_catalog_and_routine_route():
    paths = app.openapi()['paths']
    assert set(paths['/api/exercises']) == {'get', 'post'}
    assert set(paths['/api/routines']) == {'get', 'post'}
    assert set(paths['/api/routines/{routine_id}']) == {'get', 'put', 'delete'}
    assert paths['/api/routines']['post']['responses']['201']
    assert paths['/api/routines/{routine_id}']['put']['requestBody']['required']
    schemas = app.openapi()['components']['schemas']
    assert set(schemas['ExerciseResponse']['properties']) == {'id', 'slug', 'name', 'kind', 'custom'}
    assert schemas['RoutineInput']['properties']['exercises']['minItems'] == 1
    for action, status in (('duplicate', '201'), ('archive', '200'), ('restore', '200')):
        assert set(paths[f'/api/routines/{{routine_id}}/{action}']) == {'post'}
        assert paths[f'/api/routines/{{routine_id}}/{action}']['post']['responses'][status]
    assert paths['/api/routines/{routine_id}']['delete']['responses']['204']
    assert paths['/api/routines/{routine_id}']['put']['responses']['409']
    assert [p['name'] for p in paths['/api/routines']['get']['parameters']] == ['archived']
    assert schemas['RoutineResponse']['properties']['archived']['type'] == 'boolean'


def test_openapi_describes_the_routine_from_a_session_route():
    operation = app.openapi()['paths']['/api/sessions/{session_id}/routine']['post']
    assert operation['responses']['201'] and operation['responses']['404'] and operation['responses']['422']
