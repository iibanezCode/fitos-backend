from app.main import app


def test_nutrition_requires_a_session(client):
    routes = {(method.upper(), path) for path, item in app.openapi()['paths'].items()
              if path.startswith('/api/nutrition') for method in item
              if method.upper() in ('GET', 'POST', 'PATCH', 'DELETE')}
    assert len(routes) >= 7
    for method, path in routes:
        response = client.request(method, path.replace('{id}', 'bad'), json={} if method in ('POST', 'PATCH') else None)
        assert response.status_code == 401, (method, path, response.text)
