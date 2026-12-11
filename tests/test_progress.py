from datetime import datetime, time, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.models import WorkoutSession
from tests.test_acc_profile import profile
from tests.test_auth_session import login
from tests.test_his import finished
from tests.test_rtn import member_client, headers, create
from tests.test_ses import start, payload, save, finish_request

WEEK = '/api/progress/week'
TODAY = '/api/sessions/today'


def at(engine, identity, started, seconds=60):
    with Session(engine) as db:
        row = db.get(WorkoutSession, UUID(identity))
        row.started_at = started
        row.finished_at = started + timedelta(seconds=seconds)
        db.commit()


def test_the_week_counts_only_this_weeks_sessions(member_client, fake_clock, engine):
    fake_clock.value = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    routine = create(member_client, 'Fuerza')
    this_week = finished(member_client, fake_clock, routine, 10, 5)
    last_week = finished(member_client, fake_clock, routine, 20, 5)
    next_week = finished(member_client, fake_clock, routine, 30, 5)
    at(engine, this_week['session']['id'], datetime(2025, 12, 30, 10, 0, tzinfo=timezone.utc))
    at(engine, last_week['session']['id'], datetime(2025, 12, 23, 10, 0, tzinfo=timezone.utc))
    at(engine, next_week['session']['id'], datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc))
    body = member_client.get(WEEK).json()
    assert body == {'week_start': '2025-12-29', 'week_end': '2026-01-04',
                    'sessions': 1, 'volume_kg': 50.0}


def test_volume_sums_load_times_reps_of_completed_sets(member_client, fake_clock):
    fake_clock.value = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    draft = start(member_client)
    data = payload(draft)
    data['exercises'][0]['sets'] = [
        {'weight_kg': 100, 'reps': 5, 'completed': True},
        {'weight_kg': 0, 'reps': 10, 'completed': True},
        {'weight_kg': 60, 'reps': 10, 'completed': False},
    ]
    draft = save(member_client, data).json()['draft']
    fake_clock.advance(timedelta(seconds=120))
    assert finish_request(member_client, draft['version']).status_code == 201
    assert member_client.get(WEEK).json()['volume_kg'] == 500.0


def test_sunday_2330_in_madrid_stays_in_that_week(member_client, client_factory, fake_clock, engine):
    madrid = ZoneInfo('Europe/Madrid')

    def check(client, sunday):
        fake_clock.value = sunday.astimezone(timezone.utc)
        session = finished(client, fake_clock, weight=10, reps=5)
        at(engine, session['session']['id'], sunday.astimezone(timezone.utc))
        body = client.get(WEEK).json()
        assert body['sessions'] == 1
        assert body['week_end'] == sunday.date().isoformat()
        monday = sunday.date() + timedelta(days=1)
        fake_clock.value = datetime.combine(monday, time.min, tzinfo=madrid).astimezone(timezone.utc)
        assert client.get(WEEK).json()['sessions'] == 0

    check(member_client, datetime(2026, 1, 4, 23, 30, tzinfo=madrid))
    summer_sunday = datetime(2026, 7, 5, 23, 30, tzinfo=madrid)
    fake_clock.value = summer_sunday.astimezone(timezone.utc)
    summer_client = client_factory()
    assert login(summer_client).status_code == 200
    check(summer_client, summer_sunday)


def test_a_timezone_change_recalculates_the_week(member_client, fake_clock, engine):
    fake_clock.value = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)
    session = finished(member_client, fake_clock, weight=10, reps=5)
    at(engine, session['session']['id'], datetime(2026, 1, 4, 22, 30, tzinfo=timezone.utc))
    body = member_client.get(WEEK).json()
    assert (body['week_start'], body['sessions']) == ('2026-01-05', 0)
    assert profile(member_client, timezone='Europe/Helsinki').status_code == 200
    body = member_client.get(WEEK).json()
    assert (body['week_start'], body['sessions'], body['volume_kg']) == ('2026-01-05', 1, 50.0)


def test_an_empty_week_shows_zeros(member_client, fake_clock):
    fake_clock.value = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    assert member_client.get(WEEK).json() == {
        'week_start': '2025-12-29', 'week_end': '2026-01-04', 'sessions': 0, 'volume_kg': 0.0}


def test_progress_needs_a_session(client):
    assert client.get(WEEK).status_code == 401


def test_today_s_sessions_follow_the_local_day(member_client, fake_clock, engine):
    fake_clock.value = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    routine = create(member_client, 'Hoy')
    before = finished(member_client, fake_clock, routine, 10, 5)
    midnight = finished(member_client, fake_clock, routine, 10, 5)
    midday = finished(member_client, fake_clock, routine, 10, 5)
    tomorrow = finished(member_client, fake_clock, routine, 10, 5)
    at(engine, before['session']['id'], datetime(2025, 12, 31, 22, 59, tzinfo=timezone.utc))
    at(engine, midnight['session']['id'], datetime(2025, 12, 31, 23, 0, tzinfo=timezone.utc))
    at(engine, midday['session']['id'], datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc))
    at(engine, tomorrow['session']['id'], datetime(2026, 1, 1, 23, 0, tzinfo=timezone.utc))
    items = member_client.get(TODAY).json()
    assert [item['id'] for item in items] == [midnight['session']['id'], midday['session']['id']]
    assert all(set(item) == {'id', 'started_at', 'routine_name', 'kind', 'duration_s', 'distance_km'} for item in items)
    assert profile(member_client, timezone='Europe/Helsinki').status_code == 200
    items = member_client.get(TODAY).json()
    assert [item['id'] for item in items] == [before['session']['id'], midnight['session']['id'],
                                             midday['session']['id']]


def test_deleting_a_session_updates_both_weekly_figures(member_client, fake_clock):
    fake_clock.value = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    routine = create(member_client, 'Borrar')
    kept = finished(member_client, fake_clock, routine, 10, 5)
    extra = finished(member_client, fake_clock, routine, 20, 5)
    body = member_client.get(WEEK).json()
    assert (body['sessions'], body['volume_kg']) == (2, 150.0)
    assert [item['id'] for item in member_client.get(TODAY).json()] == [kept['session']['id'],
                                                                       extra['session']['id']]
    deleted = member_client.delete('/api/sessions/' + extra['session']['id'],
                                   headers=headers(member_client))
    assert deleted.status_code == 204
    body = member_client.get(WEEK).json()
    assert (body['sessions'], body['volume_kg']) == (1, 50.0)
    assert [item['id'] for item in member_client.get(TODAY).json()] == [kept['session']['id']]


def test_today_needs_a_session(client):
    assert client.get(TODAY).status_code == 401


def test_today_is_not_captured_by_the_session_detail(member_client, fake_clock):
    fake_clock.value = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    session = finished(member_client, fake_clock, weight=10, reps=5)
    result = member_client.get(TODAY)
    assert result.status_code == 200
    assert [item['id'] for item in result.json()] == [session['session']['id']]
    assert member_client.get('/api/sessions/' + session['session']['id']).status_code == 200
