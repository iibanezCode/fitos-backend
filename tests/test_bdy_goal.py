from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DBSession

from app.models import BodyGoal
from tests.test_auth_session import login
from tests.test_rtn import headers, member_client

GOAL = '/api/body/goal'
LIST = '/api/measurements'
BODY = '/api/progress/body'
TODAY = date(2026, 9, 20)


@pytest.fixture(autouse=True)
def today(fake_clock):
    fake_clock.value = datetime(2026, 9, 20, 12, 0, tzinfo=timezone.utc)


def ago(days):
    return (TODAY - timedelta(days=days)).isoformat()


def measure(client, day, weight):
    result = client.post(LIST, json={'date': day, 'weight_kg': weight}, headers=headers(client))
    assert result.status_code == 201, result.text
    return result.json()


def set_goal(client, body):
    return client.put(GOAL, json=body, headers=headers(client))


def goal_set(client, weight):
    result = set_goal(client, {'weight_kg': weight})
    assert result.status_code == 200, result.text
    return result.json()


def remove(client):
    return client.delete(GOAL, headers=headers(client))


def summary_goal(client):
    result = client.get(BODY)
    assert result.status_code == 200, result.text
    return result.json()['goal']


def another_member(client_factory, outbox, email):
    other = client_factory()
    other.post('/api/auth/register', json={'email': email, 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email=email).status_code == 200
    return other


def goal_rows(engine):
    with DBSession(engine) as db:
        return db.scalar(select(func.count()).select_from(BodyGoal))


def test_a_goal_is_set_with_the_latest_weight_as_its_start(member_client, client_factory, outbox):
    measure(member_client, '2026-09-14', 81.9)
    measure(member_client, '2026-09-10', 82.4)
    other = another_member(client_factory, outbox, 'b@example.com')
    measure(other, '2026-09-15', 70.0)
    result = set_goal(member_client, {'weight_kg': 77.0})
    assert result.status_code == 200
    assert result.json() == {'weight_kg': 77.0, 'start_kg': 81.9, 'set_on': '2026-09-14'}
    assert summary_goal(member_client) == {
        'weight_kg': 77.0, 'start_kg': 81.9, 'set_on': '2026-09-14',
        'remaining_kg': 4.9, 'progress': 0.0, 'reached': False}
    assert summary_goal(other) is None


def test_an_invalid_goal_is_rejected(member_client, client_factory, outbox, engine):
    measure(member_client, ago(2), 80.0)
    empty = another_member(client_factory, outbox, 'b@example.com')

    def fields(body):
        result = set_goal(member_client, body)
        assert result.status_code == 422, result.text
        assert result.json()['error']['code'] == 'invalid_goal'
        return result.json()['error']['fields']

    assert fields({}) == [{'field': 'weight_kg', 'code': 'required'}]
    assert fields({'weight_kg': 19.9}) == [{'field': 'weight_kg', 'code': 'range'}]
    assert fields({'weight_kg': 500.1}) == [{'field': 'weight_kg', 'code': 'range'}]
    assert fields({'weight_kg': 77.25}) == [{'field': 'weight_kg', 'code': 'decimals'}]
    result = set_goal(empty, {'weight_kg': 77.0})
    assert result.status_code == 409
    assert result.json() == {'error': {'code': 'no_measurements'}}
    assert summary_goal(member_client) is None
    assert summary_goal(empty) is None
    assert goal_rows(engine) == 0


def test_changing_the_goal_keeps_its_start(member_client):
    first = measure(member_client, ago(10), 81.9)
    goal_set(member_client, 77.0)
    measure(member_client, ago(3), 79.3)
    changed = goal_set(member_client, 75.0)
    assert changed == {'weight_kg': 75.0, 'start_kg': 81.9, 'set_on': ago(10)}
    edited = member_client.put(f"{LIST}/{first['id']}", json={'date': ago(10), 'weight_kg': 82.0},
                               headers=headers(member_client))
    assert edited.status_code == 200, edited.text
    goal = summary_goal(member_client)
    assert (goal['weight_kg'], goal['start_kg'], goal['set_on']) == (75.0, 81.9, ago(10))
    assert remove(member_client).status_code == 204
    again = goal_set(member_client, 76.0)
    assert again == {'weight_kg': 76.0, 'start_kg': 79.3, 'set_on': ago(3)}
    goal = summary_goal(member_client)
    assert (goal['weight_kg'], goal['start_kg'], goal['set_on']) == (76.0, 79.3, ago(3))


def test_a_goal_can_be_removed(member_client, client_factory, outbox, engine):
    measure(member_client, ago(1), 80.0)
    goal_set(member_client, 75.0)
    without = another_member(client_factory, outbox, 'b@example.com')
    for client in (member_client, without):
        result = remove(client)
        assert result.status_code == 204
        assert result.content == b''
        assert summary_goal(client) is None
    assert goal_rows(engine) == 0


def test_the_server_computes_what_remains_for_a_loss_and_a_gain(member_client, client_factory, outbox):
    # A loss goal of 77.0 from 81.9 whose last trend value is 79.3 (mean of 79.5, 79.3 and 79.1).
    loss = member_client
    measure(loss, ago(10), 81.9)
    goal_set(loss, 77.0)
    for days, weight in ((2, 79.5), (1, 79.3), (0, 79.1)):
        measure(loss, ago(days), weight)
    body = loss.get(BODY).json()
    assert body['trend'][-1]['weight_kg'] == 79.3
    goal = body['goal']
    assert (goal['remaining_kg'], goal['progress'], goal['reached']) == (2.3, 0.53, False)
    # The same loss goal reached: last trend value 76.8.
    reached = another_member(client_factory, outbox, 'b@example.com')
    measure(reached, ago(10), 81.9)
    goal_set(reached, 77.0)
    for days, weight in ((2, 76.9), (1, 76.8), (0, 76.7)):
        measure(reached, ago(days), weight)
    body = reached.get(BODY).json()
    assert body['trend'][-1]['weight_kg'] == 76.8
    goal = body['goal']
    assert (goal['remaining_kg'], goal['progress'], goal['reached']) == (0, 1, True)
    # A gain goal of 70.0 from 64.0 with only two measurements: no trend, the latest weight counts.
    gain = another_member(client_factory, outbox, 'c@example.com')
    measure(gain, ago(5), 64.0)
    goal_set(gain, 70.0)
    measure(gain, ago(1), 66.0)
    body = gain.get(BODY).json()
    assert body['trend'] is None and body['latest']['weight_kg'] == 66.0
    goal = body['goal']
    assert (goal['start_kg'], goal['remaining_kg'], goal['progress'], goal['reached']) == (64.0, 4.0, 0.33, False)
    # A goal equal to its start is reached whatever the current weight.
    equal = another_member(client_factory, outbox, 'd@example.com')
    measure(equal, ago(5), 80.0)
    goal_set(equal, 80.0)
    measure(equal, ago(1), 81.0)
    goal = summary_goal(equal)
    assert (goal['weight_kg'], goal['start_kg'], goal['reached']) == (80.0, 80.0, True)
    assert (goal['remaining_kg'], goal['progress']) == (0, 1)


def test_a_goal_without_measurements_has_no_figures(member_client):
    first = measure(member_client, ago(4), 80.0)
    goal_set(member_client, 75.0)
    assert member_client.delete(f"{LIST}/{first['id']}", headers=headers(member_client)).status_code == 204
    assert summary_goal(member_client) == {
        'weight_kg': 75.0, 'start_kg': 80.0, 'set_on': ago(4),
        'remaining_kg': None, 'progress': None, 'reached': False}
    result = set_goal(member_client, {'weight_kg': 74.0})
    assert result.status_code == 409
    assert result.json() == {'error': {'code': 'no_measurements'}}
    assert summary_goal(member_client)['weight_kg'] == 75.0


def test_progress_is_zero_when_the_weight_moves_away(member_client):
    measure(member_client, ago(4), 80.0)
    goal_set(member_client, 75.0)
    measure(member_client, ago(1), 82.0)
    goal = summary_goal(member_client)
    assert (goal['remaining_kg'], goal['progress'], goal['reached']) == (7.0, 0.0, False)


def test_an_invalid_change_keeps_the_goal(member_client):
    measure(member_client, ago(4), 80.0)
    goal_set(member_client, 75.0)
    for body in ({'weight_kg': None}, {'weight_kg': 'light'}, {'weight_kg': True}, [75.0]):
        result = set_goal(member_client, body)
        assert result.status_code == 422, body
    result = member_client.put(GOAL, content=b'not json', headers={**headers(member_client), 'content-type': 'application/json'})
    assert result.status_code == 422
    assert result.json()['error'] == {'code': 'invalid_goal', 'fields': [{'field': 'weight_kg', 'code': 'required'}]}
    goal = summary_goal(member_client)
    assert (goal['weight_kg'], goal['start_kg'], goal['set_on']) == (75.0, 80.0, ago(4))


def test_goal_routes_need_a_session(client):
    for method in ('put', 'delete'):
        assert getattr(client, method)(GOAL).status_code == 401, method


def test_goal_writes_need_the_csrf_token(member_client):
    measure(member_client, ago(1), 80.0)
    assert member_client.put(GOAL, json={'weight_kg': 75.0}).status_code == 403
    assert member_client.delete(GOAL).status_code == 403
    assert summary_goal(member_client) is None
