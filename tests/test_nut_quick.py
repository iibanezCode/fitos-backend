from tests.test_rtn import member_client, headers
from tests.test_nut_entries import day

URL = '/api/nutrition/entries/quick'


def quick(client, **changes):
    meal = client.get('/api/nutrition/meals').json()[0]
    body = {'date': '2026-01-01', 'meal_id': meal['id'], 'kcal': 200, 'protein': 10, 'carbs': 20, 'fat': 10, **changes}
    return client.post(URL, json=body, headers=headers(client))


def test_a_quick_entry_needs_positive_kcal_and_non_negative_macros(member_client):
    for values in ({'kcal': 0}, {'protein': -1}, {'carbs': -1}, {'fat': -1}, {'fiber': -1}):
        result = quick(member_client, **values)
        assert result.status_code == 422 and result.json()['error']['code'] == 'invalid_entry'


def test_an_incoherent_quick_entry_warns_but_saves(member_client):
    result = quick(member_client, kcal=900, protein=10, carbs=10, fat=5)
    assert result.status_code == 201 and result.json()['coherence_warning'] is True
    assert quick(member_client, kcal=200, protein=10, carbs=20, fat=10).json()['coherence_warning'] is False
    assert quick(member_client, kcal=100, protein=10, carbs=10, fat=0).json()['coherence_warning'] is False


def test_a_quick_entry_can_move_but_not_change_quantity(member_client):
    entry = quick(member_client).json()
    labels = member_client.get('/api/nutrition/meals').json()
    url = '/api/nutrition/entries/' + entry['id']
    assert member_client.patch(url, json={'quantity': 2}, headers=headers(member_client)).json()['error']['code'] == 'invalid_quantity'
    assert member_client.patch(url, json={'meal_id': labels[1]['id']}, headers=headers(member_client)).json()['meal_id'] == labels[1]['id']


def test_a_quick_entry_is_saved_and_badged(member_client):
    result = quick(member_client)
    assert result.status_code == 201
    entry = result.json()
    assert entry['source'] == 'manual_quick' and entry['name'] == 'Entrada rápida' and entry['quantity'] is None
    assert day(member_client)['totals']['kcal'] == 200
