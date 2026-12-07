from app.main import app


def test_openapi_describes_the_progress_routes():
    paths = app.openapi()['paths']
    assert '200' in paths['/api/progress/week']['get']['responses']
    assert '200' in paths['/api/sessions/today']['get']['responses']
