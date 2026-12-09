from tests.test_rtn import member_client, headers
from tests.test_nut_foods import create as food
from tests.test_rec_recipes import URL, create, item


def test_per_serving_values_divide_the_batch_from_unrounded_values(member_client):
    oats = food(member_client, kcal=370, protein=13, carbs=60, fat=7)
    recipe = create(member_client, [item(oats)], servings=3)
    assert recipe['per_serving'] == {'kcal': 123.3333, 'protein': 4.3333,
                                     'carbs': 20, 'fat': 2.3333, 'fiber': None,
                                     'fiber_partial': True}
    tiny = food(member_client, name='Tiny', kcal=0.0001, protein=0, carbs=0, fat=0)
    exact = create(member_client, [item(tiny), item(oats)], name='Exact', servings=3)
    assert exact['per_serving']['kcal'] == 123.3334


def test_recipe_fiber_is_partial_when_an_ingredient_lacks_it(member_client):
    oats = food(member_client, fiber=8)
    milk = food(member_client, name='Milk', basis='ml', fiber=None)
    partial = create(member_client, [item(oats), item(milk, 100, 'ml')])
    assert partial['batch']['fiber'] == 8
    assert partial['per_serving']['fiber'] == 4
    assert partial['batch']['fiber_partial'] is True
    absent = create(member_client, [item(milk, 100, 'ml')], name='Milk drink')
    assert absent['batch']['fiber'] is None
    assert absent['per_serving']['fiber'] is None
    assert absent['per_serving']['fiber_partial'] is True


def test_editing_a_food_updates_the_recipes_that_use_it(member_client):
    oats = food(member_client, kcal=100)
    recipe = create(member_client, [item(oats)])
    assert recipe['batch']['kcal'] == 100
    changed = member_client.patch('/api/nutrition/foods/' + oats['id'], json={'kcal': 200, 'name': 'New oats'}, headers=headers(member_client))
    assert changed.status_code == 200
    current = member_client.get(URL + '/' + recipe['id']).json()
    assert current['batch']['kcal'] == 200
    assert current['per_serving']['kcal'] == 100
    assert current['ingredients'][0]['name'] == 'New oats'


def test_a_food_used_by_a_recipe_cannot_be_deleted(member_client):
    oats = food(member_client)
    create(member_client, [item(oats)], name='Tortitas')
    create(member_client, [item(oats)], name='Gachas')
    response = member_client.delete('/api/nutrition/foods/' + oats['id'], headers=headers(member_client))
    assert response.status_code == 409
    assert response.json() == {'error': {'code': 'food_in_recipe', 'recipes': ['Gachas', 'Tortitas']}}
    assert member_client.get('/api/nutrition/foods').json() == [oats]
    assert len(member_client.get(URL).json()) == 2
