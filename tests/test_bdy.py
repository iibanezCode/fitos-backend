from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import pytest

from tests.test_acc_profile import profile
from tests.test_auth_session import login
from tests.test_rtn import headers, member_client

LIST = '/api/measurements'
BODY = '/api/progress/body'
TODAY = date(2026, 1, 15)


@pytest.fixture(autouse=True)
def today(fake_clock):
    fake_clock.value = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)


def ago(days):
    return (TODAY - timedelta(days=days)).isoformat()


def save(client, days, weight, **extra):
    return client.post(LIST, json={'date': ago(days), 'weight_kg': weight, **extra},
                       headers=headers(client))


def saved(client, days, weight, **extra):
    result = save(client, days, weight, **extra)
    assert result.status_code == 201, result.text
    return result.json()


def second_member(client_factory, outbox):
    other = client_factory()
    other.post('/api/auth/register', json={'email': 'b@example.com', 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email='b@example.com').status_code == 200
    return other


def test_a_measurement_is_saved(member_client):
    older = saved(member_client, 5, 79.0)
    result = save(member_client, 2, 78.4, waist_cm=84.0, note='en ayunas')
    assert result.status_code == 201
    created = result.json()
    assert {k: created[k] for k in ('date', 'weight_kg', 'waist_cm', 'note')} == {
        'date': ago(2), 'weight_kg': 78.4, 'waist_cm': 84.0, 'note': 'en ayunas'}
    items = member_client.get(LIST).json()['items']
    assert [i['id'] for i in items] == [created['id'], older['id']]
    assert saved(member_client, 1, 78.0)['waist_cm'] is None


def test_a_date_holds_one_measurement(member_client):
    first = saved(member_client, 2, 78.4)
    result = save(member_client, 2, 70.0, waist_cm=80.0)
    assert result.status_code == 409
    assert result.json() == {'error': {'code': 'measurement_exists', 'id': first['id']}}
    assert member_client.get(LIST).json()['items'] == [first]


def test_an_invalid_measurement_is_rejected(member_client):
    def fields(body):
        result = member_client.post(LIST, json=body, headers=headers(member_client))
        assert result.status_code == 422, result.text
        assert result.json()['error']['code'] == 'invalid_measurement'
        return result.json()['error']['fields']
    ok = {'date': ago(1), 'weight_kg': 78.4}
    assert fields({'date': ago(1)}) == [{'field': 'weight_kg', 'code': 'required'}]
    assert fields({**ok, 'weight_kg': None}) == [{'field': 'weight_kg', 'code': 'required'}]
    assert fields({**ok, 'weight_kg': 19.9}) == [{'field': 'weight_kg', 'code': 'range'}]
    assert fields({**ok, 'weight_kg': 500.1}) == [{'field': 'weight_kg', 'code': 'range'}]
    assert fields({**ok, 'weight_kg': 78.45}) == [{'field': 'weight_kg', 'code': 'decimals'}]
    assert fields({**ok, 'weight_kg': 500.05}) == [{'field': 'weight_kg', 'code': 'range'}]
    assert fields({**ok, 'weight_kg': 'heavy'}) == [{'field': 'weight_kg', 'code': 'range'}]
    assert fields({**ok, 'waist_cm': 29.9}) == [{'field': 'waist_cm', 'code': 'range'}]
    assert fields({**ok, 'note': 'x' * 201}) == [{'field': 'note', 'code': 'too_long'}]
    assert fields({**ok, 'date': ago(-1)}) == [{'field': 'date', 'code': 'future_date'}]
    assert fields({'date': 'yesterday', 'weight_kg': 78.4}) == [{'field': 'date', 'code': 'range'}]
    assert fields({'weight_kg': 19.9, 'waist_cm': 301, 'note': 'y' * 201, 'date': ago(-3)}) == [
        {'field': 'date', 'code': 'future_date'}, {'field': 'weight_kg', 'code': 'range'},
        {'field': 'waist_cm', 'code': 'range'}, {'field': 'note', 'code': 'too_long'}]
    broken = member_client.post(LIST, content='{', headers={
        **headers(member_client), 'content-type': 'application/json'})
    assert broken.status_code == 422 and broken.json()['error']['code'] == 'invalid_measurement'
    assert member_client.get(LIST).json() == {'items': []}
    assert member_client.post(LIST, json={**ok, 'weight_kg': 78.40, 'note': ''},
                              headers=headers(member_client)).json()['note'] is None


def test_the_date_limit_uses_the_member_timezone(member_client, fake_clock):
    assert profile(member_client, timezone='Pacific/Kiritimati').status_code == 200
    fake_clock.value = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    assert save(member_client, -1, 70.0).status_code == 201
    assert save(member_client, -2, 70.0).status_code == 422


def test_a_measurement_can_be_edited(member_client):
    first = saved(member_client, 2, 78.4)
    saved(member_client, 1, 78.0)
    url = f"{LIST}/{first['id']}"
    result = member_client.put(url, json={'date': ago(3), 'weight_kg': 78.6},
                               headers=headers(member_client))
    assert result.status_code == 200
    assert (result.json()['date'], result.json()['weight_kg']) == (ago(3), 78.6)
    clash = member_client.put(url, json={'date': ago(1), 'weight_kg': 70.0},
                              headers=headers(member_client))
    assert clash.status_code == 409 and clash.json()['error']['code'] == 'measurement_exists'
    items = {i['id']: i for i in member_client.get(LIST).json()['items']}
    assert (items[first['id']]['date'], items[first['id']]['weight_kg']) == (ago(3), 78.6)
    same = member_client.put(url, json={'date': ago(3), 'weight_kg': 78.7},
                             headers=headers(member_client))
    assert same.status_code == 200
    bad = member_client.put(url, json={'date': ago(3), 'weight_kg': 1}, headers=headers(member_client))
    assert bad.status_code == 422


def test_a_measurement_can_be_deleted_after_confirming(member_client):
    kept = saved(member_client, 3, 80.0, waist_cm=90.0)
    gone = saved(member_client, 1, 79.0, waist_cm=89.0)
    assert member_client.get(BODY).json()['latest']['date'] == ago(1)
    result = member_client.delete(f"{LIST}/{gone['id']}", headers=headers(member_client))
    assert result.status_code == 204
    assert [i['id'] for i in member_client.get(LIST).json()['items']] == [kept['id']]
    summary = member_client.get(BODY).json()
    assert summary['count'] == 1 and summary['latest']['date'] == ago(3)
    again = member_client.delete(f"{LIST}/{gone['id']}", headers=headers(member_client))
    assert again.status_code == 404
    assert member_client.delete(f'{LIST}/not-a-uuid', headers=headers(member_client)).status_code == 404


def test_another_member_s_measurements_are_unreachable(member_client, client_factory, outbox):
    mine = saved(member_client, 2, 78.4)
    other = second_member(client_factory, outbox)
    url = f"{LIST}/{mine['id']}"
    assert other.put(url, json={'date': ago(2), 'weight_kg': 60.0},
                     headers=headers(other)).status_code == 404
    assert other.delete(url, headers=headers(other)).status_code == 404
    assert other.get(LIST).json() == {'items': []}
    assert other.get(BODY).json()['latest'] is None
    assert member_client.get(LIST).json()['items'] == [mine]
    assert other.put(f'{LIST}/{uuid4()}', json={}, headers=headers(other)).status_code == 404


def test_the_latest_measurement_is_the_most_recent_date(member_client):
    saved(member_client, 1, 78.0)
    saved(member_client, 3, 80.0)
    assert member_client.get(BODY).json()['latest'] == {
        'date': ago(1), 'weight_kg': 78.0, 'waist_cm': None}


def test_the_trend_appears_at_the_third_measurement(member_client):
    for days, weight in ((4, 80.0), (3, 79.0)):
        saved(member_client, days, weight)
    first = member_client.get(BODY).json()
    assert (first['trend'], first['trend_window_days'], first['change_kg']) == (None, None, None)
    for days, weight in ((2, 78.0), (1, 77.0), (0, 76.0)):
        saved(member_client, days, weight)
    body = member_client.get(BODY).json()
    assert body['trend'] == [{'date': ago(2), 'weight_kg': 79.0},
                             {'date': ago(1), 'weight_kg': 78.5},
                             {'date': ago(0), 'weight_kg': 78.0}]
    assert (body['trend_window_days'], body['change_kg'], body['count']) == (7, -1.0, 5)
    assert (body['from'], body['to']) == (ago(89), ago(0))


def test_the_trend_falls_back_to_14_days(member_client):
    for days, weight in ((12, 80.0), (9, 79.0), (2, 78.0)):
        saved(member_client, days, weight)
    body = member_client.get(BODY).json()
    assert body['trend'] == [{'date': ago(2), 'weight_kg': 79.0}]
    assert (body['trend_window_days'], body['change_kg']) == (14, None)


def test_hoy_gets_a_simple_14_day_change(member_client, client_factory, outbox):
    for days, weight in ((20, 82.0), (13, 81.0), (7, 80.0), (0, 79.0)):
        saved(member_client, days, weight)
    assert member_client.get(BODY).json()['delta_14d_kg'] == -2.0
    other = second_member(client_factory, outbox)
    for days, weight in ((20, 82.0), (13, 81.0), (0, 79.0)):
        assert save(other, days, weight).status_code == 201
    assert other.get(BODY).json()['delta_14d_kg'] is None


def test_the_waist_chart_needs_three_values(member_client):
    saved(member_client, 3, 80.0, waist_cm=90.0)
    saved(member_client, 2, 79.5, waist_cm=89.0)
    third = saved(member_client, 1, 79.0)
    assert member_client.get(BODY).json()['waist_chart'] is False
    result = member_client.put(f"{LIST}/{third['id']}", json={
        'date': ago(1), 'weight_kg': 79.0, 'waist_cm': 88.0}, headers=headers(member_client))
    assert result.status_code == 200
    assert member_client.get(BODY).json()['waist_chart'] is True


def test_measurement_routes_need_a_session(client):
    for method, path in (('get', LIST), ('post', LIST), ('get', BODY),
                         ('put', f'{LIST}/{uuid4()}'), ('delete', f'{LIST}/{uuid4()}')):
        assert getattr(client, method)(path).status_code == 401, (method, path)
