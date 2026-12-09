from tests.test_rtn import member_client, headers
from tests.test_nut_foods import create as food
from tests.test_auth_session import login

URL = '/api/nutrition/recipes'


def body(items, name='Gachas', servings=2):
    return {'name': name, 'servings': servings, 'ingredients': items}


def item(food_row, quantity=100, unit='g'):
    return {'food_id': food_row['id'], 'quantity': quantity, 'unit': unit}


def create(client, items, name='Gachas', servings=2):
    response = client.post(URL, json=body(items, name, servings), headers=headers(client))
    assert response.status_code == 201, response.text
    return response.json()


def test_a_recipe_is_created_from_the_member_s_foods(member_client):
    oats = food(member_client, kcal=389, protein=16.9, carbs=66.3, fat=6.9)
    milk = food(member_client, name='Leche', basis='ml', kcal=45, protein=3, carbs=5, fat=1.5)
    recipe = create(member_client, [item(oats), item(milk, 100, 'ml')])
    assert recipe['batch']['kcal'] == 434
    assert recipe['per_serving']['kcal'] == 217
    assert recipe['batch']['protein'] == 19.9
    assert [row['name'] for row in recipe['ingredients']] == ['Avena', 'Leche']
    assert member_client.get(URL + '/' + recipe['id']).json() == recipe


def test_an_invalid_recipe_is_rejected(member_client):
    oats = food(member_client)
    valid = item(oats)
    cases = [
        (body([valid], name=' '), 'name_required'),
        (body([valid], servings=0), 'invalid_servings'),
        (body([valid], servings=101), 'invalid_servings'),
        (body([]), 'invalid_ingredients'),
        (body([valid] * 2), 'invalid_ingredients'),
        (body([valid] * 31), 'invalid_ingredients'),
        (body([item(oats, 0)]), 'invalid_ingredients'),
        (body([item(oats, True)]), 'invalid_ingredients'),
        (body([item(oats, 1.12345)]), 'invalid_ingredients'),
        (body([item(oats, 10**400)]), 'invalid_ingredients'),
        (body([item(oats, 2, 'ml')]), 'invalid_ingredients'),
        (body([item(oats, 2, 'serving')]), 'invalid_ingredients'),
    ]
    for payload, code in cases:
        response = member_client.post(URL, json=payload, headers=headers(member_client))
        assert response.status_code == 422, response.text
        assert response.json()['error']['code'] == code
        assert member_client.get(URL).json() == []
    create(member_client, [valid])
    taken = member_client.post(URL, json=body([valid], name='gAcHaS'), headers=headers(member_client))
    assert taken.status_code == 422 and taken.json()['error']['code'] == 'name_taken'
    assert len(member_client.get(URL).json()) == 1


def test_a_recipe_cannot_use_another_member_s_food(member_client, client_factory, outbox):
    own = food(member_client)
    other = client_factory()
    other.post('/api/auth/register', json={'email': 'another@example.com', 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email='another@example.com').status_code == 200
    response = other.post(URL, json=body([item(own)]), headers=headers(other))
    assert response.status_code == 404
    assert other.get(URL).json() == []


def test_recipes_are_listed_by_name_with_their_per_serving_values(member_client):
    oats = food(member_client)
    create(member_client, [item(oats)], name='Zeta')
    create(member_client, [item(oats, 200)], name='alfa')
    rows = member_client.get(URL).json()
    assert [row['name'] for row in rows] == ['alfa', 'Zeta']
    assert all(set(row) == {'id', 'name', 'servings', 'ingredient_count', 'per_serving'} for row in rows)
    assert rows[0]['ingredient_count'] == 1 and rows[0]['per_serving']['kcal'] == 370


def test_editing_a_recipe_recomputes_its_values(member_client):
    oats = food(member_client)
    milk = food(member_client, name='Leche', basis='ml', kcal=40)
    recipe = create(member_client, [item(oats)])
    response = member_client.patch(URL + '/' + recipe['id'], json={'ingredients': [item(milk, 100, 'ml')], 'servings': 4}, headers=headers(member_client))
    assert response.status_code == 200, response.text
    changed = response.json()
    assert changed['name'] == 'Gachas' and changed['per_serving']['kcal'] == 10
    assert [row['food_id'] for row in changed['ingredients']] == [milk['id']]
    invalid = member_client.patch(URL + '/' + recipe['id'], json={'ingredients': [item(oats, 0)]}, headers=headers(member_client))
    assert invalid.status_code == 422
    assert member_client.get(URL + '/' + recipe['id']).json() == changed


def test_a_recipe_is_duplicated_with_a_copy_name(member_client):
    oats = food(member_client)
    source = create(member_client, [item(oats)])
    first = member_client.post(URL + '/' + source['id'] + '/duplicate', headers=headers(member_client))
    second = member_client.post(URL + '/' + source['id'] + '/duplicate', headers=headers(member_client))
    assert first.status_code == second.status_code == 201
    assert first.json()['name'] == 'Gachas (copia)'
    assert second.json()['name'] == 'Gachas (copia 2)'
    assert first.json()['ingredients'] == source['ingredients']


def test_a_member_s_recipes_are_private(member_client, client_factory, outbox):
    oats = food(member_client)
    recipe = create(member_client, [item(oats)])
    other = client_factory()
    other.post('/api/auth/register', json={'email': 'other-rec@example.com', 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email='other-rec@example.com').status_code == 200
    path = URL + '/' + recipe['id']
    assert other.get(URL).json() == []
    for method, suffix, payload in [('get', '', None), ('patch', '', {'name': 'X'}),
                                    ('post', '/duplicate', None), ('delete', '', None)]:
        response = other.request(method.upper(), path + suffix, json=payload, headers=headers(other))
        assert response.status_code == 404
    for method, suffix in [('get', ''), ('patch', ''), ('post', '/duplicate'), ('delete', '')]:
        assert member_client.request(method.upper(), URL + '/bad' + suffix,
                                     json={} if method == 'patch' else None,
                                     headers=headers(member_client)).status_code == 404
    anonymous = client_factory()
    assert anonymous.get(URL).status_code == 401
    assert member_client.delete(path, headers=headers(member_client)).status_code == 204
    assert member_client.get(path).status_code == 404


def test_deleting_a_recipe_keeps_the_logged_entries(member_client):
    from tests.test_rec_log import log, entry_in_day

    oats = food(member_client)
    recipe = create(member_client, [item(oats)])
    meal = member_client.get('/api/nutrition/meals').json()[0]
    entry = log(member_client, meal, recipe).json()
    assert member_client.delete(URL + '/' + recipe['id'], headers=headers(member_client)).status_code == 204
    kept = entry_in_day(member_client, entry['id'])
    assert kept == {**entry, 'recipe_id': None}
    assert member_client.get(URL + '/' + recipe['id']).status_code == 404
