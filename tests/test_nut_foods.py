from uuid import uuid4
from tests.test_rtn import member_client, headers
from tests.test_auth_session import login

URL = '/api/nutrition/foods'


def payload(name='Avena', **changes):
    return {'name': name, 'basis': 'g', 'kcal': 370, 'protein': 13, 'carbs': 60, 'fat': 7, **changes}


def create(client, **changes):
    response = client.post(URL, json=payload(**changes), headers=headers(client))
    assert response.status_code == 201, response.text
    return response.json()


def invalid(response, code, fields=None):
    assert response.status_code == 422, response.text
    assert response.json()['error']['code'] == code
    if fields is not None:
        assert response.json()['error']['fields'] == fields


def test_a_manual_food_is_created_with_its_macros(member_client):
    food = create(member_client)
    assert food['name'] == 'Avena' and food['basis'] == 'g' and food['source'] == 'manual'
    assert food['fiber'] is None
    for key, value in [('kcal', 370), ('protein', 13), ('carbs', 60), ('fat', 7)]:
        assert food[key] == value and isinstance(food[key], (int, float))
    assert member_client.get(URL).json() == [food]


def test_a_food_without_its_required_macros_is_rejected(member_client):
    for change, field in [({'name': ' '}, 'name'), ({'protein': None}, 'protein'), ({'fat': -1}, 'fat')]:
        invalid(member_client.post(URL, json=payload(**change), headers=headers(member_client)), 'invalid_food', [field])
    body = payload(); del body['carbs']
    invalid(member_client.post(URL, json=body, headers=headers(member_client)), 'invalid_food', ['carbs'])
    assert member_client.get(URL).json() == []


def test_fiber_is_optional_on_a_food(member_client):
    assert create(member_client, fiber=8)['fiber'] == 8
    other = create(member_client, name='Arroz', fiber=None, serving_size=None)
    assert other['fiber'] is None and other['serving_size'] is None


def test_foods_are_searched_by_name_ignoring_letter_case(member_client):
    for name in ('Avena', 'Arroz', 'Pollo'):
        create(member_client, name=name)
    for query in ('av', 'AV', ' av '):
        assert [x['name'] for x in member_client.get(URL, params={'q': query}).json()] == ['Avena']
    assert [x['name'] for x in member_client.get(URL, params={'q': ''}).json()] == ['Arroz', 'Avena', 'Pollo']


def test_a_member_s_foods_are_private(member_client, client_factory, outbox):
    food = create(member_client)
    other = client_factory()
    other.post('/api/auth/register', json={'email': 'other@example.com', 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email='other@example.com').status_code == 200
    assert other.get(URL).json() == []
    assert other.patch(URL + '/' + food['id'], json={'name': 'X'}, headers=headers(other)).status_code == 404
    assert other.delete(URL + '/' + food['id'], headers=headers(other)).status_code == 404
    assert member_client.get(URL).json() == [food]


def test_a_malformed_food_id_answers_404(member_client):
    assert member_client.patch(URL + '/bad', json={'name': 'X'}, headers=headers(member_client)).status_code == 404
    assert member_client.delete(URL + '/bad', headers=headers(member_client)).status_code == 404


def test_search_escapes_wildcards_and_orders_by_name(member_client):
    for name in ('z_1', 'A%1', 'B_2', 'a%2', 'Normal', 'C\\3'):
        create(member_client, name=name)
    assert [x['name'] for x in member_client.get(URL, params={'q': '%'}).json()] == ['A%1', 'a%2']
    assert [x['name'] for x in member_client.get(URL, params={'q': '_'}).json()] == ['B_2', 'z_1']
    assert [x['name'] for x in member_client.get(URL, params={'q': '\\'}).json()] == ['C\\3']


def test_food_values_outside_the_bounds_are_rejected(member_client):
    for key, value in [('kcal', 1e8), ('kcal', 10**400), ('kcal', -1), ('kcal', '1'), ('kcal', True), ('kcal', 1.12345), ('name', 7), ('name', 'x'*121), ('basis', 'kg'), ('serving_size', 0)]:
        invalid(member_client.post(URL, json=payload(**{key: value}), headers=headers(member_client)), 'invalid_food', [key])
    for value in ('NaN', 'Infinity'):
        raw = '{"name":"Avena","basis":"g","kcal":' + value + ',"protein":13,"carbs":60,"fat":7}'
        invalid(member_client.post(URL, content=raw, headers={**headers(member_client), 'Content-Type': 'application/json'}), 'invalid_food', ['kcal'])
    body = payload(); del body['basis']
    invalid(member_client.post(URL, json=body, headers=headers(member_client)), 'invalid_food', ['basis'])
    assert member_client.get(URL).json() == []
    food = create(member_client, name='  Oats  ', kcal=0, extra='ignored')
    assert food['name'] == 'Oats' and food['kcal'] == 0 and 'extra' not in food
    for key, value in [('kcal', 1e8), ('kcal', 10**400), ('name', 7), ('basis', 'kg'), ('serving_size', -1)]:
        invalid(member_client.patch(URL + '/' + food['id'], json={key: value}, headers=headers(member_client)), 'invalid_food', [key])
    for method, endpoint in [('post', URL), ('patch', URL + '/' + food['id'])]:
        invalid(getattr(member_client, method)(endpoint, json=['not an object'], headers=headers(member_client)), 'invalid_request')
        invalid(getattr(member_client, method)(endpoint, content='{bad', headers={**headers(member_client), 'Content-Type': 'application/json'}), 'invalid_request')
    assert member_client.get(URL).json() == [food]


def test_a_food_can_be_edited_and_deleted(member_client):
    food = create(member_client, fiber=8, serving_size=50)
    endpoint = URL + '/' + food['id']
    invalid(member_client.patch(endpoint, json={'name': 'Changed', 'kcal': -1}, headers=headers(member_client)), 'invalid_food', ['kcal'])
    assert member_client.get(URL).json() == [food]
    for body, fields in [({'name': None}, ['name']), ({}, []), ({'unknown': 1}, [])]:
        invalid(member_client.patch(endpoint, json=body, headers=headers(member_client)), 'invalid_food', fields)
    updated = member_client.patch(endpoint, json={'name': '  Arroz  ', 'fiber': None, 'serving_size': None, 'unknown': 1}, headers=headers(member_client))
    assert updated.status_code == 200 and updated.json()['name'] == 'Arroz'
    assert updated.json()['fiber'] is None and updated.json()['serving_size'] is None
    assert updated.json()['kcal'] == food['kcal']
    assert member_client.delete(endpoint, headers=headers(member_client)).status_code == 204
    assert member_client.get(URL).json() == []
