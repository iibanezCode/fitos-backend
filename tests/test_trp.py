from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.orm import Session

from app.models import Member, WorkoutSession
from tests.test_acc_profile import profile
from tests.test_rtn import create, headers, member_client

TARGET = '/api/training/target'
TRAINING = '/api/progress/training'
WEEK = '/api/progress/week'
MADRID = ZoneInfo('Europe/Madrid')
MONDAY = date(2026, 1, 12)


@pytest.fixture(autouse=True)
def today(fake_clock):
    fake_clock.value = datetime(2026, 1, 14, 12, 0, tzinfo=timezone.utc)


def put(client, value):
    return client.put(TARGET, json={'sessions_per_week': value}, headers=headers(client))


def week_monday(weeks_ago):
    return MONDAY - timedelta(days=7 * weeks_ago)


def sessions(client, engine, weeks_ago, count, offset=0):
    """Insert finished sessions on weekdays of the week starting `weeks_ago` weeks before this Monday."""
    routine = create(client, f'R{weeks_ago}{offset}')
    with Session(engine) as db:
        member = db.query(Member).one()
        ids = []
        for index in range(count):
            day = week_monday(weeks_ago) + timedelta(days=(index + offset) % 7)
            started = datetime.combine(day, time(10, 0), tzinfo=MADRID).astimezone(timezone.utc)
            row = WorkoutSession(member_id=member.id, routine_id=UUID(routine['id']), routine_name='R',
                                 started_at=started, finished_at=started + timedelta(minutes=30))
            db.add(row); db.flush(); ids.append(str(row.id))
        db.commit()
    return ids


def streak(client):
    result = client.get(TRAINING)
    assert result.status_code == 200, result.text
    return result.json()['streak']


def test_the_target_is_3_by_default(member_client):
    assert member_client.get(TARGET).json() == {'sessions_per_week': 3, 'next': None}
    assert member_client.get(TRAINING).json()['target'] == {'sessions_per_week': 3, 'next': None}


def test_a_new_target_applies_from_the_next_monday(member_client, fake_clock):
    first, second = put(member_client, 4), put(member_client, 5)
    assert first.status_code == second.status_code == 200
    assert first.json() == {'sessions_per_week': 3,
                            'next': {'sessions_per_week': 4, 'effective_from': '2026-01-19'}}
    expected = {'sessions_per_week': 3, 'next': {'sessions_per_week': 5, 'effective_from': '2026-01-19'}}
    assert second.json() == expected
    assert member_client.get(TARGET).json() == expected
    assert member_client.get(TRAINING).json()['target'] == expected
    fake_clock.value = datetime(2026, 1, 19, 8, 0, tzinfo=timezone.utc)
    assert member_client.get(TARGET).json() == {'sessions_per_week': 5, 'next': None}
    assert put(member_client, 6).json()['next']['effective_from'] == '2026-01-26'
    assert put(member_client, 5).json() == {'sessions_per_week': 5, 'next': None}


@pytest.mark.parametrize('value', [0, 15, 2.5, 4.0, True, '4', None, -1])
def test_an_invalid_target_is_rejected(member_client, value):
    result = put(member_client, value)
    assert result.status_code == 422
    assert result.json() == {'error': {'code': 'invalid_target'}}
    missing = member_client.put(TARGET, json={}, headers=headers(member_client))
    assert missing.status_code == 422 and missing.json() == {'error': {'code': 'invalid_target'}}
    assert member_client.get(TARGET).json() == {'sessions_per_week': 3, 'next': None}


def test_past_weeks_keep_the_target_they_had(member_client, fake_clock, engine):
    for ago in (3, 2, 1, 0):
        sessions(member_client, engine, ago, 3)
    assert put(member_client, 4).status_code == 200
    fake_clock.value = datetime(2026, 1, 19, 12, 0, tzinfo=timezone.utc)
    assert member_client.get(TARGET).json()['sessions_per_week'] == 4
    assert streak(member_client) == {'current_weeks': 4, 'best_weeks': 4}
    sessions(member_client, engine, -1, 3)  # the week of Jan 19 now needs 4
    fake_clock.value = datetime(2026, 1, 26, 12, 0, tzinfo=timezone.utc)
    assert streak(member_client) == {'current_weeks': 0, 'best_weeks': 4}


def test_the_streak_counts_consecutive_met_weeks(member_client, engine):
    for ago, count in ((3, 3), (2, 4), (1, 3), (0, 1)):
        sessions(member_client, engine, ago, count)
    body = member_client.get(TRAINING).json()
    assert body['streak'] == {'current_weeks': 3, 'best_weeks': 3}
    assert (body['sessions'], body['target']['sessions_per_week']) == (1, 3)
    assert body['week_start'] == '2026-01-12' and body['week_end'] == '2026-01-18'
    assert body['active_days'] == 1


def test_the_current_week_never_counts(member_client, engine):
    for ago in (3, 2, 1):
        sessions(member_client, engine, ago, 3)
    sessions(member_client, engine, 0, 3)
    body = member_client.get(TRAINING).json()
    assert body['streak'] == {'current_weeks': 3, 'best_weeks': 3}
    assert body['sessions'] == 3
    assert body['active_days'] == 3


def test_a_missed_week_resets_the_streak(member_client, engine):
    for ago, count in ((4, 3), (3, 3), (2, 2), (1, 3)):
        sessions(member_client, engine, ago, count)
    assert streak(member_client) == {'current_weeks': 1, 'best_weeks': 2}


def test_deleting_a_session_recomputes_the_streak(member_client, engine):
    oldest = sessions(member_client, engine, 3, 3)
    for ago in (2, 1):
        sessions(member_client, engine, ago, 3)
    assert streak(member_client) == {'current_weeks': 3, 'best_weeks': 3}
    deleted = member_client.delete('/api/sessions/' + oldest[0], headers=headers(member_client))
    assert deleted.status_code == 204
    assert streak(member_client) == {'current_weeks': 2, 'best_weeks': 2}


def test_a_timezone_change_recomputes_the_streak(member_client, engine, fake_clock):
    fake_clock.value = datetime(2026, 1, 21, 12, 0, tzinfo=timezone.utc)
    routine = create(member_client, 'Zona')
    with Session(engine) as db:
        member = db.query(Member).one()
        for day, clock_time in ((MONDAY, time(10, 0)), (MONDAY + timedelta(days=2), time(10, 0)),
                                (MONDAY + timedelta(days=6), time(23, 30))):
            started = datetime.combine(day, clock_time, tzinfo=MADRID).astimezone(timezone.utc)
            db.add(WorkoutSession(member_id=member.id, routine_id=UUID(routine['id']), routine_name='Z',
                                  started_at=started, finished_at=started + timedelta(minutes=30)))
        db.commit()
    assert streak(member_client) == {'current_weeks': 1, 'best_weeks': 1}
    assert profile(member_client, timezone='Europe/Helsinki').status_code == 200
    assert streak(member_client) == {'current_weeks': 0, 'best_weeks': 0}
    assert member_client.get(TRAINING).json()['sessions'] == 1


def test_the_week_route_is_unchanged_and_training_needs_a_session(member_client, client_factory):
    assert set(member_client.get(WEEK).json()) == {'week_start', 'week_end', 'sessions', 'volume_kg'}
    anonymous = client_factory()
    assert anonymous.get(TRAINING).status_code == 401
    assert anonymous.get(TARGET).status_code == 401
