from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import NutritionEntry
from tests.test_auth_session import login
from tests.test_nut_entries import day
from tests.test_nut_foods import create as food
from tests.test_rec_recipes import URL as RECIPES, create as recipe_create, item
from tests.test_rtn import headers, member_client

URL = '/api/nutrition/entries/recipe'


def setup(client):
    meal = client.get('/api/nutrition/meals').json()[0]
    oats = food(client, kcal=389, protein=16.9, carbs=66.3, fat=6.9)
    milk = food(client, name='Leche', basis='ml', kcal=45, protein=3, carbs=5, fat=1.5)
    recipe = recipe_create(client, [item(oats), item(milk, 100, 'ml')])
    return meal, oats, milk, recipe


def log(client, meal, recipe, servings=1, **changes):
    body = {'date': '2026-01-01', 'meal_id': meal['id'], 'recipe_id': recipe['id'],
            'servings': servings, **changes}
    return client.post(URL, json=body, headers=headers(client))


def entry_in_day(client, entry_id):
    rows = [entry for meal in day(client)['meals'] for entry in meal['entries']]
    return next(entry for entry in rows if entry['id'] == entry_id)


def snapshot(entry):
    return {key: entry[key] for key in ('name', 'quantity', 'unit', 'kcal', 'protein', 'carbs', 'fat', 'fiber')}


def test_a_recipe_is_logged_by_servings_as_a_snapshot(member_client):
    meal, _, _, recipe = setup(member_client)
    response = log(member_client, meal, recipe, 0.5)
    assert response.status_code == 201, response.text
    entry = response.json()
    assert (entry['source'], entry['unit'], entry['quantity'], entry['recipe_id']) == (
        'manual', 'serving', 0.5, recipe['id'])
    assert entry['name'] == 'Gachas' and entry['kcal'] == 108.5
    breakfast = day(member_client)['meals'][0]
    assert breakfast['name'] == 'Desayuno' and breakfast['entries'][0] == entry
    assert day(member_client)['totals']['kcal'] == 108.5


def test_a_recipe_entry_needs_valid_servings_date_and_owners(member_client, client_factory, outbox, engine):
    meal, _, _, recipe = setup(member_client)
    other = client_factory()
    other.post('/api/auth/register', json={'email': 'other-rec-log@example.com', 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email='other-rec-log@example.com').status_code == 200
    other_meal, _, _, other_recipe = setup(other)
    for servings in (0, -1, '1', True, 1.12345):
        result = log(member_client, meal, recipe, servings)
        assert result.status_code == 422 and result.json()['error']['code'] == 'invalid_quantity'
    assert log(member_client, meal, recipe, date='2099-01-01').json()['error']['code'] == 'future_date'
    for changes in ({'meal_id': other_meal['id']}, {'recipe_id': other_recipe['id']},
                    {'meal_id': str(uuid4())}, {'recipe_id': str(uuid4())}):
        assert log(member_client, meal, recipe, **changes).status_code == 404
    for changes, field in (({'date': 'bad'}, 'date'), ({'meal_id': 'bad'}, 'meal_id'),
                           ({'recipe_id': 'bad'}, 'recipe_id')):
        result = log(member_client, meal, recipe, **changes)
        assert result.status_code == 422 and field in result.json()['error']['fields']
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(NutritionEntry)) == 0


def test_editing_a_recipe_entry_recomputes_from_its_snapshot(member_client):
    meal, _, _, recipe = setup(member_client)
    original = log(member_client, meal, recipe).json()
    assert original['kcal'] == 217
    changed = member_client.patch('/api/nutrition/entries/' + original['id'],
                                  json={'quantity': 2}, headers=headers(member_client))
    assert changed.status_code == 200, changed.text
    entry = changed.json()
    for key in ('kcal', 'protein', 'carbs', 'fat'):
        assert entry[key] == 2 * original[key]
    assert entry['kcal'] == 434
    member_client.patch(RECIPES + '/' + recipe['id'], json={'servings': 4}, headers=headers(member_client))
    assert entry_in_day(member_client, entry['id']) == entry


def test_recipe_entries_keep_the_snapshot_when_the_recipe_changes(member_client):
    meal, oats, milk, recipe = setup(member_client)
    entry = log(member_client, meal, recipe, 1.5).json()
    original = snapshot(entry)
    member_client.patch('/api/nutrition/foods/' + oats['id'], json={'kcal': 400}, headers=headers(member_client))
    assert snapshot(entry_in_day(member_client, entry['id'])) == original
    member_client.patch(RECIPES + '/' + recipe['id'],
                        json={'name': 'Gachas nuevas', 'ingredients': [item(milk, 200, 'ml')]},
                        headers=headers(member_client))
    assert snapshot(entry_in_day(member_client, entry['id'])) == original
    assert member_client.delete(RECIPES + '/' + recipe['id'], headers=headers(member_client)).status_code == 204
    after = entry_in_day(member_client, entry['id'])
    assert snapshot(after) == original and after['recipe_id'] is None
