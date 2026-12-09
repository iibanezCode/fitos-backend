from tests.test_nut_entries import setup, log, day
from tests.test_rtn import member_client
from tests.test_tgt_target import put


def test_the_day_returns_the_remaining_against_its_target(member_client):
    assert put(member_client).status_code == 200
    meal, food = setup(member_client, kcal=3360, protein=100, carbs=200, fat=40)
    assert log(member_client, meal, food).status_code == 201
    result = day(member_client)
    assert result['totals']['kcal'] == 1680
    for key in ('kcal', 'protein', 'carbs', 'fat'):
        assert result['remaining'][key] == result['target'][key] - result['totals'][key]
    assert result['remaining']['kcal'] == 720


def test_an_exceeded_target_is_stated_neutrally(member_client):
    assert put(member_client, kcal=2000).status_code == 200
    meal, food = setup(member_client, kcal=4260)
    assert log(member_client, meal, food).status_code == 201
    response = member_client.get('/api/nutrition/day')
    assert response.status_code == 200 and response.json()['remaining']['kcal'] == -130


def test_an_empty_day_with_a_target_shows_the_full_target(member_client):
    target = put(member_client, fiber=30).json()['target']
    result = day(member_client)
    assert result['totals'] is None
    assert all(result['remaining'][key] == target[key] for key in ('kcal', 'protein', 'carbs', 'fat'))
    assert result['remaining']['fiber'] is None


def test_remaining_fiber_needs_both_the_target_and_the_data(member_client):
    assert put(member_client, fiber=30).status_code == 200
    meal, no_fiber = setup(member_client)
    assert log(member_client, meal, no_fiber).status_code == 201
    assert day(member_client)['remaining']['fiber'] is None
    meal, with_fiber = setup(member_client, name='Fibra', fiber=10)
    assert log(member_client, meal, with_fiber).status_code == 201
    assert day(member_client)['remaining']['fiber'] == 25
    assert put(member_client, fiber=None).status_code == 200
    assert day(member_client)['remaining']['fiber'] is None
