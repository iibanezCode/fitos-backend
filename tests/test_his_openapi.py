from app.main import app


def test_openapi_describes_the_history_routes():
    paths = app.openapi()['paths']
    collection = paths['/api/sessions']
    assert '200' in collection['get']['responses']
    detail = paths['/api/sessions/{session_id}']
    assert {'200', '404'} <= set(detail['get']['responses'])
    assert {'204', '404'} <= set(detail['delete']['responses'])
