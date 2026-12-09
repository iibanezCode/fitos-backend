from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import Member, NutritionTarget
from tests.test_rtn import member_client, headers
from tests.test_auth_session import login

URL = '/api/nutrition/target'
GOOD = {'kcal': 2400, 'protein': 160, 'carbs': 240, 'fat': 80}


def put(client, **changes):
    return client.put(URL, json={**GOOD, **changes}, headers=headers(client))


def test_a_target_is_set_from_today(member_client, fake_clock, engine):
    fake_clock.value = datetime(2026, 1, 1, 1, tzinfo=timezone.utc)
    with Session(engine) as db:
        member = db.query(Member).one()
        member.timezone = 'America/Los_Angeles'
        db.commit()
    result = put(member_client)
    assert result.status_code == 200, result.text
    target = result.json()['target']
    assert target['effective_from'] == '2025-12-31' and target['effective_to'] is None
    assert target['source'] == 'self' and target['kcal'] == 2400
    assert member_client.get(URL).json()['target'] == target


def test_a_target_needs_positive_kcal_and_non_negative_macros(member_client, engine):
    original = put(member_client).json()['target']
    for changes, field in [({'kcal': 0}, 'kcal'), ({'protein': -1}, 'protein'),
                           ({'carbs': '20'}, 'carbs'), ({'fat': True}, 'fat'),
                           ({'fiber': -1}, 'fiber'), ({'kcal': 1.12345}, 'kcal')]:
        response = put(member_client, **changes)
        assert response.status_code == 422 and field in response.json()['error']['fields']
    assert member_client.get(URL).json()['target'] == original
    with Session(engine) as db:
        assert db.query(NutritionTarget).count() == 1


def test_an_incoherent_target_warns_but_saves(member_client):
    first = put(member_client, kcal=2000, protein=100, carbs=100, fat=20)
    assert first.status_code == 200 and first.json()['target']['coherence_warning'] is True
    assert first.json()['target']['kcal'] == 2000
    second = put(member_client)
    assert second.status_code == 200 and second.json()['target']['coherence_warning'] is False


def test_a_member_without_a_target_has_none(member_client):
    assert member_client.get(URL).json() == {'target': None}
    day = member_client.get('/api/nutrition/day').json()
    assert day['target'] is None and day['remaining'] is None


def test_targets_belong_to_their_member(member_client, client_factory, outbox):
    first = put(member_client).json()['target']
    other = client_factory()
    other.post('/api/auth/register', json={'email': 'targets-other@example.com', 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email='targets-other@example.com').status_code == 200
    assert other.get(URL).json() == {'target': None}
    second = put(other, kcal=2000).json()['target']
    assert first['id'] != second['id']
    assert member_client.get(URL).json()['target']['id'] == first['id']
    assert [r['id'] for r in other.get('/api/nutrition/targets').json()] == [second['id']]
    visitor = client_factory()
    for method, path in [('get', URL), ('put', URL), ('get', '/api/nutrition/targets')]:
        response = getattr(visitor, method)(path, json=GOOD) if method == 'put' else visitor.get(path)
        assert response.status_code == 401
