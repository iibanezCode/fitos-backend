from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import NutritionEntry
from tests.test_nut_foods import create as food_create
from tests.test_rtn import member_client, headers
from tests.test_auth_session import login

URL = '/api/nutrition/entries'


def setup(client, **food_values):
    meal = client.get('/api/nutrition/meals').json()[0]
    food = food_create(client, **food_values)
    return meal, food


def log(client, meal, food, **changes):
    body = {'date': '2026-01-01', 'meal_id': meal['id'], 'food_id': food['id'], 'quantity': 50, 'unit': 'g', **changes}
    return client.post(URL, json=body, headers=headers(client))


def day(client, date='2026-01-01'):
    result = client.get('/api/nutrition/day', params={'date': date})
    assert result.status_code == 200, result.text
    return result.json()


def test_a_serving_is_converted_with_the_food_s_serving_size(member_client):
    meal, food = setup(member_client, serving_size=30)
    result = log(member_client, meal, food, quantity=2, unit='serving')
    assert result.status_code == 201 and result.json()['kcal'] == 222
    _, no_size = setup(member_client, name='Sin tamaño')
    assert log(member_client, meal, no_size, unit='serving').json()['error']['code'] == 'invalid_quantity'


def test_entries_keep_the_snapshot_when_the_food_changes(member_client):
    meal, food = setup(member_client)
    first = log(member_client, meal, food).json()
    member_client.patch('/api/nutrition/foods/' + food['id'], json={'kcal': 400}, headers=headers(member_client))
    assert log(member_client, meal, food).json()['kcal'] == 200
    assert first['kcal'] == 185


def test_an_entry_needs_a_valid_quantity_and_meal(member_client):
    meal, food = setup(member_client)
    for changes in ({'quantity': 0}, {'quantity': -1}, {'unit': 'ml'}, {'unit': 'kg'}, {'meal_id': str(uuid4())}, {'food_id': str(uuid4())}):
        response = log(member_client, meal, food, **changes)
        assert response.status_code in (404, 422), response.text


def test_a_future_date_is_read_only(member_client, fake_clock):
    meal, food = setup(member_client)
    fake_clock.value = datetime(2025, 12, 31, 23, 30, tzinfo=timezone.utc)
    assert log(member_client, meal, food, date='2026-01-02').json()['error']['code'] == 'future_date'
    assert log(member_client, meal, food).status_code == 201


def test_editing_an_entry_recalculates_from_its_snapshot(member_client):
    meal, food = setup(member_client)
    entry = log(member_client, meal, food).json()
    member_client.patch('/api/nutrition/foods/' + food['id'], json={'kcal': 100}, headers=headers(member_client))
    other = member_client.get('/api/nutrition/meals').json()[2]
    result = member_client.patch(URL + '/' + entry['id'], json={'quantity': 100, 'meal_id': other['id']}, headers=headers(member_client))
    assert result.status_code == 200 and result.json()['kcal'] == 370 and result.json()['meal_id'] == other['id']


def test_entry_bodies_are_validated_and_private(member_client, client_factory, outbox):
    meal, food = setup(member_client)
    for changes, field in [({'date': '2026-1-1'}, 'date'), ({'meal_id': 'bad'}, 'meal_id'), ({'food_id': 'bad'}, 'food_id'), ({'unit': 'bad'}, 'unit')]:
        response = log(member_client, meal, food, **changes)
        assert response.status_code == 422 and field in response.json()['error']['fields']
    for quantity in (True, '1', 1.12345, 100000000):
        assert log(member_client, meal, food, quantity=quantity).status_code == 422
    entry = log(member_client, meal, food).json()
    assert member_client.patch(URL + '/' + entry['id'], json={}, headers=headers(member_client)).status_code == 422
    assert member_client.delete(URL + '/bad', headers=headers(member_client)).status_code == 404
    assert member_client.patch(URL + '/bad', json={'quantity': 1}, headers=headers(member_client)).status_code == 404
    for method in ('post', 'patch'):
        endpoint = URL if method == 'post' else URL + '/' + entry['id']
        assert getattr(member_client, method)(endpoint, json=[1], headers=headers(member_client)).json()['error']['code'] == 'invalid_request'
        assert getattr(member_client, method)(endpoint, content='{bad', headers={**headers(member_client), 'Content-Type': 'application/json'}).json()['error']['code'] == 'invalid_request'
    other = client_factory()
    other.post('/api/auth/register', json={'email': 'private-entry@example.com', 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email='private-entry@example.com').status_code == 200
    assert other.patch(URL + '/' + entry['id'], json={'quantity': 1}, headers=headers(other)).status_code == 404
    assert other.delete(URL + '/' + entry['id'], headers=headers(other)).status_code == 404
    other_meal = other.get('/api/nutrition/meals').json()[0]
    assert log(member_client, meal, food, meal_id=other_meal['id']).status_code == 404
    assert log(member_client, meal, food, food_id=food_create(other)['id']).status_code == 404
    assert member_client.patch(URL + '/' + entry['id'], json={'meal_id': other_meal['id']}, headers=headers(member_client)).status_code == 404


def test_a_zero_fiber_is_a_value_and_a_missing_fiber_is_not(member_client, engine):
    meal, food = setup(member_client, fiber=0)
    _, other = setup(member_client, name='Sin fibra')
    assert log(member_client, meal, food).json()['fiber'] == 0
    assert log(member_client, meal, other).json()['fiber'] is None
    with Session(engine) as db:
        assert {row.fiber for row in db.scalars(select(NutritionEntry))} == {Decimal('0.0000'), None}


def test_deleting_a_food_nulls_the_entry_reference_and_keeps_the_snapshot(member_client, engine):
    meal, food = setup(member_client)
    log(member_client, meal, food)
    log(member_client, meal, food, quantity=75)
    _, other = setup(member_client, name='Otra comida')
    other_entry = log(member_client, meal, other).json()
    fields = ('name', 'unit', 'quantity', 'basis', 'serving_size', 'base_kcal', 'base_protein', 'base_carbs', 'base_fat', 'base_fiber', 'kcal', 'protein', 'carbs', 'fat', 'fiber')
    with Session(engine) as db:
        before = {row.id: (row.food_id, tuple(getattr(row, field) for field in fields)) for row in db.scalars(select(NutritionEntry))}
    assert member_client.delete('/api/nutrition/foods/' + food['id'], headers=headers(member_client)).status_code == 204
    with Session(engine) as db:
        for row in db.scalars(select(NutritionEntry)):
            assert tuple(getattr(row, field) for field in fields) == before[row.id][1]
            assert row.food_id == (before[row.id][0] if str(row.id) == other_entry['id'] else None)


def test_a_label_with_entries_cannot_be_removed(member_client, client_factory, outbox):
    meal, food = setup(member_client)
    log(member_client, meal, food)
    result = member_client.delete('/api/nutrition/meals/' + meal['id'], headers=headers(member_client))
    assert result.status_code == 409 and result.json()['error']['code'] == 'label_has_entries'
    empty = member_client.get('/api/nutrition/meals').json()[1]
    assert member_client.delete('/api/nutrition/meals/' + empty['id'], headers=headers(member_client)).status_code == 204
    other = client_factory()
    other.post('/api/auth/register', json={'email': 'foreign-label@example.com', 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email='foreign-label@example.com').status_code == 200
    foreign_label = other.get('/api/nutrition/meals').json()[0]
    assert member_client.delete('/api/nutrition/meals/' + foreign_label['id'], headers=headers(member_client)).status_code == 404


def test_removing_a_label_keeps_positions_contiguous(member_client, client_factory, outbox):
    labels = member_client.get('/api/nutrition/meals').json()
    food = food_create(member_client)
    entry = log(member_client, labels[2], food).json()
    result = member_client.delete('/api/nutrition/meals/' + labels[1]['id'], headers=headers(member_client))
    assert result.status_code == 204
    remaining = member_client.get('/api/nutrition/meals').json()
    assert [row['position'] for row in remaining] == [0, 1, 2]
    assert [row['id'] for row in remaining] == [labels[i]['id'] for i in (0, 2, 3)]
    assert day(member_client)['meals'][1]['entries'][0]['id'] == entry['id']
    other = client_factory()
    other.post('/api/auth/register', json={'email': 'all-labels@example.com', 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email='all-labels@example.com').status_code == 200
    for row in other.get('/api/nutrition/meals').json():
        assert other.delete('/api/nutrition/meals/' + row['id'], headers=headers(other)).status_code == 204
    assert [row['name'] for row in other.get('/api/nutrition/meals').json()] == ['Desayuno', 'Comida', 'Cena', 'Snacks']


def test_a_logged_food_stores_values_computed_from_the_quantity(member_client):
    meal, food = setup(member_client)
    result = log(member_client, meal, food)
    assert result.status_code == 201 and result.json()['kcal'] == 185
    assert day(member_client)['totals']['kcal'] == 185


def test_entries_survive_the_deletion_of_their_food(member_client):
    meal, food = setup(member_client)
    entry = log(member_client, meal, food).json()
    member_client.delete('/api/nutrition/foods/' + food['id'], headers=headers(member_client))
    assert day(member_client)['meals'][0]['entries'][0]['name'] == entry['name']


def test_deleting_an_entry_updates_the_day(member_client, client_factory, outbox):
    meal, food = setup(member_client)
    first = log(member_client, meal, food).json()
    log(member_client, meal, food)
    assert day(member_client)['totals']['kcal'] == 370
    assert member_client.delete(URL + '/' + first['id'], headers=headers(member_client)).status_code == 204
    assert day(member_client)['totals']['kcal'] == 185
    assert member_client.delete(URL + '/' + first['id'], headers=headers(member_client)).status_code == 404
    other = client_factory()
    other.post('/api/auth/register', json={'email': 'foreign-delete@example.com', 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email='foreign-delete@example.com').status_code == 200
    remaining = day(member_client)['meals'][0]['entries'][0]['id']
    assert other.delete(URL + '/' + remaining, headers=headers(other)).status_code == 404


def test_renamed_and_reordered_labels_apply_to_the_day(member_client):
    labels = member_client.get('/api/nutrition/meals').json()
    food = food_create(member_client)
    log(member_client, labels[3], food)
    log(member_client, labels[3], food, date='2025-12-31')
    response = member_client.patch('/api/nutrition/meals/' + labels[3]['id'], json={'name': 'Merienda', 'position': 2}, headers=headers(member_client))
    assert response.status_code == 200
    assert day(member_client)['meals'][2]['name'] == 'Merienda'
    assert len(day(member_client)['meals'][2]['entries']) == 1
    assert day(member_client, '2025-12-31')['meals'][2]['name'] == 'Merienda'
    assert len(day(member_client, '2025-12-31')['meals'][2]['entries']) == 1
