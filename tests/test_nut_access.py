from app.main import app
from tests.test_rtn import member_client


def test_nutrition_requires_a_session(client):
    routes = {(method.upper(), path) for path, item in app.openapi()['paths'].items()
              if path.startswith('/api/nutrition') for method in item
              if method.upper() in ('GET', 'POST', 'PATCH', 'DELETE')}
    assert len(routes) >= 7
    for method, path in routes:
        response = client.request(method, path.replace('{id}', 'bad'), json={} if method in ('POST', 'PATCH') else None)
        assert response.status_code == 401, (method, path, response.text)


def test_recipe_entry_requires_csrf(member_client):
    assert member_client.post('/api/nutrition/entries/recipe', json={}).status_code == 403
