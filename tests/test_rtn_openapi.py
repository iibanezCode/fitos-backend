from app.main import app


def test_openapi_describes_every_catalog_and_routine_route():
    paths = app.openapi()['paths']
    assert set(paths['/api/exercises']) == {'get'}
    assert set(paths['/api/routines']) == {'get', 'post'}
    assert set(paths['/api/routines/{routine_id}']) == {'get', 'put'}
    assert paths['/api/routines']['post']['responses']['201']
    assert paths['/api/routines/{routine_id}']['put']['requestBody']['required']
    schemas = app.openapi()['components']['schemas']
    assert set(schemas['ExerciseResponse']['properties']) == {'id', 'slug', 'name'}
    assert schemas['RoutineInput']['properties']['exercises']['minItems'] == 1
    assert not any('/routines' in path and any(s in path for s in ('delete', 'archive', 'duplicate')) for path in paths)
