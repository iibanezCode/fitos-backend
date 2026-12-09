from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import Member
from tests.test_nut_entries import setup, log, day
from tests.test_nut_quick import quick
from tests.test_rtn import member_client, headers


def test_the_day_lists_entries_by_meal_with_computed_totals(member_client):
    meal, food = setup(member_client)
    log(member_client, meal, food)
    result = day(member_client)
    assert len(result['meals']) == 4 and result['meals'][0]['meal_id'] == meal['id']
    assert result['totals']['kcal'] == 185 and result['totals']['protein'] == 6.5


def test_display_rounding_is_applied_only_when_showing_values(member_client):
    meal, food = setup(member_client, kcal=33.3333)
    log(member_client, meal, food, quantity=100)
    log(member_client, meal, food, quantity=100)
    assert day(member_client)['totals']['kcal'] == 66.6666


def test_fiber_is_totaled_only_from_entries_that_have_it(member_client):
    meal, food = setup(member_client, fiber=10)
    _, other = setup(member_client, name='Sin fibra')
    log(member_client, meal, food)
    log(member_client, meal, other)
    assert day(member_client)['totals']['fiber'] == 5
    assert day(member_client)['totals']['fiber_partial'] is True
    log(member_client, meal, other, date='2025-12-31')
    assert day(member_client, '2025-12-31')['totals']['fiber'] is None
    assert day(member_client, '2025-12-31')['totals']['fiber_partial'] is False


def test_an_empty_day_shows_no_totals(member_client):
    result = day(member_client)
    assert result['totals'] is None and len(result['meals']) == 4
    assert all(not meal['entries'] for meal in result['meals'])


def test_the_day_defaults_to_today_in_the_member_s_timezone(member_client, fake_clock, engine):
    fake_clock.value = datetime(2025, 12, 31, 23, 30, tzinfo=timezone.utc)
    assert member_client.get('/api/nutrition/day').json()['date'] == '2026-01-01'
    with Session(engine) as db:
        member = db.query(Member).one()
        member.timezone = 'America/Los_Angeles'
        db.commit()
    fake_clock.value = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert member_client.get('/api/nutrition/day').json()['date'] == '2025-12-31'


def test_a_future_day_is_flagged_read_only(member_client):
    assert day(member_client, '2026-01-02')['readonly'] is True
    assert day(member_client, '2026-01-01')['readonly'] is False


def test_an_invalid_day_date_is_rejected(member_client):
    for value in ('2026-1-1', '2026-02-30', 'nonsense'):
        result = member_client.get('/api/nutrition/day', params={'date': value})
        assert result.status_code == 422 and result.json()['error']['code'] == 'invalid_date'


def test_the_day_keeps_the_contract_keys(member_client):
    result = day(member_client)
    assert set(result) == {'date', 'readonly', 'meals', 'totals', 'target', 'remaining'}
    assert set(result['meals'][0]) == {'meal_id', 'name', 'entries'}
