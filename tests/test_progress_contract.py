from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from tests.test_acc_profile import profile
from tests.test_his import finished
from tests.test_progress import at
from tests.test_rtn import create, member_client

WEEK = '/api/progress/week'
TODAY = '/api/sessions/today'


def test_week_dates_are_local_calendar_dates_in_the_member_timezone(member_client, fake_clock, engine):
    helsinki = ZoneInfo('Europe/Helsinki')
    assert profile(member_client, timezone='Europe/Helsinki').status_code == 200
    monday = datetime(2026, 1, 5, 0, 30, tzinfo=helsinki)
    fake_clock.value = monday.astimezone(timezone.utc)
    session = finished(member_client, fake_clock, weight=10, reps=5)
    at(engine, session['session']['id'], monday.astimezone(timezone.utc))
    body = member_client.get(WEEK).json()
    assert (body['week_start'], body['week_end'], body['sessions']) == (
        '2026-01-05', '2026-01-11', 1)
    sunday = datetime(2026, 1, 4, 23, 59, tzinfo=helsinki)
    fake_clock.value = sunday.astimezone(timezone.utc)
    body = member_client.get(WEEK).json()
    assert (body['week_start'], body['week_end'], body['sessions']) == (
        '2025-12-29', '2026-01-04', 0)


def test_week_runs_monday_to_sunday_on_every_weekday(member_client, fake_clock):
    first_day = date(2025, 12, 29)
    for offset in range(7):
        day = first_day + timedelta(days=offset)
        fake_clock.value = datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=12)
        body = member_client.get(WEEK).json()
        week_start = date.fromisoformat(body['week_start'])
        week_end = date.fromisoformat(body['week_end'])
        assert week_start == day - timedelta(days=day.weekday())
        assert week_start.weekday() == 0
        assert week_end == week_start + timedelta(days=6)
        assert week_end.weekday() == 6


def test_today_orders_by_started_at_then_id(member_client, fake_clock, engine):
    fake_clock.value = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    routine = create(member_client, 'Orden')
    late = finished(member_client, fake_clock, routine, 10, 5)
    tied_a = finished(member_client, fake_clock, routine, 20, 5)
    tied_b = finished(member_client, fake_clock, routine, 30, 5)
    early = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)
    after = datetime(2026, 1, 1, 18, 0, tzinfo=timezone.utc)
    at(engine, late['session']['id'], after)
    at(engine, tied_a['session']['id'], early)
    at(engine, tied_b['session']['id'], early)
    tied = sorted([tied_a['session']['id'], tied_b['session']['id']])
    items = member_client.get(TODAY).json()
    assert [item['id'] for item in items] == tied + [late['session']['id']]
