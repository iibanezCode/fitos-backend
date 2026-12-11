from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.orm import Session

from app.models import Member, WorkoutSession, WorkoutSessionExercise, WorkoutSessionSet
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


def test_an_invalid_target_is_rejected(member_client):
    error = {'error': {'code': 'invalid_target'}}
    for value in (0, 15, 2.5, 4.0, True, '4', None, -1):
        result = put(member_client, value)
        assert (result.status_code, result.json()) == (422, error), value
    missing = member_client.put(TARGET, json={}, headers=headers(member_client))
    assert (missing.status_code, missing.json()) == (422, error)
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


RECORDS = '/api/progress/records'
EXERCISES = '/api/progress/exercises'
VOLUME = '/api/progress/volume'


def catalog(client):
    rows = client.get('/api/exercises').json()
    return rows[0]['id'], rows[1]['id']


def lifted(client, engine, day, work, pending=(), hour=10):
    """Insert a finished session on `day` with {exercise_id: [(weight, reps), ...]} completed sets."""
    routine = create(client, f'L{day}{hour}{len(work)}')
    with Session(engine) as db:
        member = db.query(Member).one()
        started = datetime.combine(day, time(hour, 0), tzinfo=MADRID).astimezone(timezone.utc)
        row = WorkoutSession(member_id=member.id, routine_id=UUID(routine['id']), routine_name='R',
                             started_at=started, finished_at=started + timedelta(minutes=30))
        db.add(row); db.flush()
        for position, (exercise_id, sets) in enumerate(work.items()):
            line = WorkoutSessionExercise(session_id=row.id, position=position, exercise_id=UUID(exercise_id))
            db.add(line); db.flush()
            done = [(w, r, True) for w, r in sets] + [(w, r, False) for w, r in pending]
            for index, (weight, reps, completed) in enumerate(done):
                db.add(WorkoutSessionSet(session_exercise_id=line.id, position=index, weight_kg=weight,
                                         reps=reps, completed=completed))
        db.commit()
        return str(row.id)


def test_the_record_is_the_heaviest_set_per_exercise(member_client, engine):
    bench, _ = catalog(member_client)
    lifted(member_client, engine, week_monday(3), {bench: [(100, 5)]})
    lifted(member_client, engine, week_monday(2), {bench: [(100, 8), (90, 10)]}, pending=[(120, 5)])
    lifted(member_client, engine, week_monday(1), {bench: [(100, 8)]})
    exercises = member_client.get(RECORDS).json()['exercises']
    assert [(e['exercise_id'], e['weight_kg'], e['reps'], e['date']) for e in exercises] == [
        (bench, 100.0, 8, week_monday(2).isoformat())]
    assert exercises[0]['name']


def test_the_best_session_is_the_one_with_the_highest_volume(member_client, engine):
    bench, _ = catalog(member_client)
    lifted(member_client, engine, week_monday(3), {bench: [(100, 80)]})
    best = lifted(member_client, engine, week_monday(2), {bench: [(105, 100)]})
    lifted(member_client, engine, week_monday(1), {bench: [(100, 90)]})
    body = member_client.get(RECORDS).json()
    assert body['best_session'] == {'session_id': best, 'routine_name': 'R', 'volume_kg': 10500.0,
                                    'date': week_monday(2).isoformat()}
    assert body['longest_streak_weeks'] == member_client.get(TRAINING).json()['streak']['best_weeks']
    assert member_client.get(RECORDS).json()['exercises'][0]['weight_kg'] == 105.0


def test_zero_load_sets_make_no_record(member_client, engine):
    bench, _ = catalog(member_client)
    lifted(member_client, engine, week_monday(1), {bench: [(0, 12), (0, 10)]})
    body = member_client.get(RECORDS).json()
    assert body['exercises'] == []
    assert body['best_session']['volume_kg'] == 0.0


def test_deleting_the_record_session_falls_back(member_client, engine):
    bench, _ = catalog(member_client)
    lifted(member_client, engine, week_monday(2), {bench: [(90, 6)]})
    newest = lifted(member_client, engine, week_monday(1), {bench: [(100, 5)]})
    assert member_client.get(RECORDS).json()['exercises'][0]['weight_kg'] == 100.0
    assert member_client.delete(f'/api/sessions/{newest}', headers=headers(member_client)).status_code == 204
    after = member_client.get(RECORDS).json()['exercises']
    assert [(e['weight_kg'], e['reps']) for e in after] == [(90.0, 6)]


def test_finishing_reports_the_records_it_beats(member_client, engine):
    from tests.test_ses import start, payload, save, finish_request
    bench, other = catalog(member_client)
    lifted(member_client, engine, week_monday(1), {bench: [(100, 5)]})
    routine = create(member_client, 'Hoy')
    draft = start(member_client, routine)
    ids = [e['exercise_id'] for e in draft['exercises']]
    data = payload(draft)
    data['exercises'][0]['sets'][0] = {'weight_kg': 102.5, 'reps': 5, 'completed': True}
    data['exercises'][1]['sets'][0] = {'weight_kg': 50, 'reps': 5, 'completed': True}
    # make the first exercise the one that was done before and the second a first-time exercise
    data['exercises'][0]['exercise_id'] = bench
    assert bench not in ids[1:]
    saved = save(member_client, data)
    assert saved.status_code == 200, saved.text
    version = saved.json()['draft']['version']
    result = finish_request(member_client, version)
    assert result.status_code == 201, result.text
    records = result.json()['summary']['new_records']
    assert [(r['exercise_id'], r['weight_kg'], r['reps']) for r in records] == [(bench, 102.5, 5)]
    assert records[0]['name']
    assert ids[1] not in [r['exercise_id'] for r in records]


def test_an_exercise_shows_its_top_set_and_volume_per_session(member_client, engine):
    bench, other = catalog(member_client)
    old = lifted(member_client, engine, week_monday(12), {bench: [(200, 5)]})
    first = lifted(member_client, engine, week_monday(5), {bench: [(60, 10), (80, 5)], other: [(10, 10)]})
    second = lifted(member_client, engine, week_monday(3), {bench: [(80, 8), (80, 6)]})
    third = lifted(member_client, engine, week_monday(1), {bench: [(85, 5)]})
    body = member_client.get(f'/api/progress/exercises/{bench}').json()
    assert body['exercise_id'] == bench
    assert body['points'] == [
        {'session_id': first, 'date': week_monday(5).isoformat(), 'top_weight_kg': 80.0, 'top_reps': 5, 'volume_kg': 1000.0},
        {'session_id': second, 'date': week_monday(3).isoformat(), 'top_weight_kg': 80.0, 'top_reps': 8, 'volume_kg': 1120.0},
        {'session_id': third, 'date': week_monday(1).isoformat(), 'top_weight_kg': 85.0, 'top_reps': 5, 'volume_kg': 425.0}]
    assert old not in [p['session_id'] for p in body['points']]
    assert {e['exercise_id'] for e in member_client.get(EXERCISES).json()} == {bench, other}
    assert member_client.get(f'/api/progress/exercises/{uuid4_str()}').status_code == 404


def uuid4_str():
    from uuid import uuid4
    return str(uuid4())


def test_weekly_volume_covers_twelve_weeks(member_client, engine):
    bench, _ = catalog(member_client)
    lifted(member_client, engine, week_monday(0), {bench: [(10, 10)]})
    lifted(member_client, engine, week_monday(2), {bench: [(50, 10)]})
    lifted(member_client, engine, week_monday(2), {bench: [(20, 5)]}, hour=18)
    lifted(member_client, engine, week_monday(12), {bench: [(999, 9)]})
    weeks = member_client.get(VOLUME).json()['weeks']
    assert [w['week_start'] for w in weeks] == [week_monday(n).isoformat() for n in range(11, -1, -1)]
    by = {w['week_start']: w for w in weeks}
    assert by[week_monday(2).isoformat()] == {'week_start': week_monday(2).isoformat(), 'sessions': 2, 'volume_kg': 600.0}
    assert by[week_monday(0).isoformat()]['sessions'] == 1 and by[week_monday(0).isoformat()]['volume_kg'] == 100.0
    assert by[week_monday(1).isoformat()] == {'week_start': week_monday(1).isoformat(), 'sessions': 0, 'volume_kg': 0.0}


def cardio_on(client, engine, day, entries, hour=10):
    """Insert a finished cardio session on `day`; entries are (slug, duration_s, distance_km)."""
    from tests.test_his import add_cardio, email_of
    started = datetime.combine(day, time(hour, 0), tzinfo=MADRID).astimezone(timezone.utc)
    return add_cardio(engine, email_of(engine), [(slug, seconds, km, None, None) for slug, seconds, km in entries],
                      started)


def bench_id(client):
    return next(e['id'] for e in client.get('/api/exercises', params={'q': 'Press banca'}).json()
                if e['name'] == 'Press banca')


def cardio_id(client, name='Correr'):
    from tests.test_car import eid
    return eid(client, name)


def test_cardio_sessions_reach_the_weekly_target(member_client, engine):
    sessions(member_client, engine, 1, 1)
    cardio_on(member_client, engine, week_monday(1) + timedelta(days=2), [('running', 1800, 5)])
    cardio_on(member_client, engine, week_monday(1) + timedelta(days=4), [('walking', 1800, 3)])
    assert member_client.get(TARGET).json()['sessions_per_week'] == 3
    assert streak(member_client) == {'current_weeks': 1, 'best_weeks': 1}


def test_deleting_a_cardio_session_recomputes_the_streak(member_client, engine):
    sessions(member_client, engine, 1, 1)
    gone = cardio_on(member_client, engine, week_monday(1) + timedelta(days=2), [('running', 1800, 5)])
    cardio_on(member_client, engine, week_monday(1) + timedelta(days=4), [('walking', 1800, 3)])
    assert streak(member_client) == {'current_weeks': 1, 'best_weeks': 1}
    assert member_client.delete(f'/api/sessions/{gone}', headers=headers(member_client)).status_code == 204
    assert streak(member_client) == {'current_weeks': 0, 'best_weeks': 0}


def test_cardio_days_are_active_days(member_client, engine, fake_clock):
    fake_clock.value = datetime(2026, 1, 16, 12, 0, tzinfo=timezone.utc)
    lifted(member_client, engine, week_monday(0), {bench_id(member_client): [(100, 5)]})
    cardio_on(member_client, engine, week_monday(0), [('running', 1800, 5)], hour=18)
    cardio_on(member_client, engine, week_monday(0) + timedelta(days=2), [('walking', 1800, 3)])
    body = member_client.get(TRAINING).json()
    assert (body['sessions'], body['active_days']) == (3, 2)
    assert body['volume_kg'] == 500.0


def test_cardio_makes_no_records_and_no_progression(member_client, engine):
    bench = bench_id(member_client)
    strength = lifted(member_client, engine, week_monday(1), {bench: [(80, 5)]})
    cardio_on(member_client, engine, week_monday(1) + timedelta(days=1), [('running', 1800, 5)])
    records = member_client.get(RECORDS).json()
    assert [e['exercise_id'] for e in records['exercises']] == [bench]
    assert records['best_session']['session_id'] == strength
    run = cardio_id(member_client)
    created = member_client.post('/api/sessions/cardio', headers=headers(member_client),
                                 json={'entries': [{'exercise_id': run, 'duration_s': 1800, 'distance_km': 5}]})
    assert created.status_code == 201, created.text
    assert 'new_records' not in created.json()['summary']
    assert member_client.get(f'/api/progress/exercises/{run}').status_code == 404
    assert [e['exercise_id'] for e in member_client.get(RECORDS).json()['exercises']] == [bench]


def test_the_exercise_selector_lists_only_strength_exercises(member_client, engine):
    bench = bench_id(member_client)
    lifted(member_client, engine, week_monday(1), {bench: [(80, 5)]})
    cardio_on(member_client, engine, week_monday(1) + timedelta(days=1), [('running', 1800, 5)])
    run = cardio_id(member_client)
    assert [e['exercise_id'] for e in member_client.get(EXERCISES).json()] == [bench]
    assert member_client.get(f'/api/progress/exercises/{run}').status_code == 404
    assert member_client.get(f'/api/progress/exercises/{bench}').status_code == 200


def test_the_weekly_volume_does_not_switch_for_a_cardio_week(member_client, engine):
    bench = bench_id(member_client)
    for weeks_ago in range(4):
        lifted(member_client, engine, week_monday(weeks_ago), {bench: [(10, 10)]})
    for weeks_ago in range(4, 12):
        cardio_on(member_client, engine, week_monday(weeks_ago), [('running', 1800, 5)])
    weeks = member_client.get(VOLUME).json()['weeks']
    assert len(weeks) == 12
    by = {w['week_start']: w for w in weeks}
    for weeks_ago in range(4):
        assert by[week_monday(weeks_ago).isoformat()] == {
            'week_start': week_monday(weeks_ago).isoformat(), 'sessions': 1, 'volume_kg': 100.0}
    for weeks_ago in range(4, 12):
        assert by[week_monday(weeks_ago).isoformat()] == {
            'week_start': week_monday(weeks_ago).isoformat(), 'sessions': 0, 'volume_kg': 0.0}


CARDIO = '/api/progress/cardio'


def test_the_cardio_figures_cover_twelve_weeks(member_client, engine):
    cardio_on(member_client, engine, week_monday(3), [('running', 1800, 5)])
    cardio_on(member_client, engine, week_monday(3) + timedelta(days=2), [('walking', 1800, 3)])
    cardio_on(member_client, engine, week_monday(1), [('elliptical', 2700, None)])
    body = member_client.get(CARDIO).json()
    assert [w['week_start'] for w in body['weeks']] == [week_monday(n).isoformat() for n in range(11, -1, -1)]
    by = {w['week_start']: w for w in body['weeks']}
    assert by[week_monday(3).isoformat()] == {'week_start': week_monday(3).isoformat(), 'sessions': 2,
                                              'duration_s': 3600, 'distance_km': 8.0}
    assert by[week_monday(1).isoformat()] == {'week_start': week_monday(1).isoformat(), 'sessions': 1,
                                              'duration_s': 2700, 'distance_km': None}
    others = [w for key, w in by.items() if key not in (week_monday(3).isoformat(), week_monday(1).isoformat())]
    assert len(others) == 10 and all((w['sessions'], w['duration_s'], w['distance_km']) == (0, None, None)
                                     for w in others)
    assert (body['sessions'], body['duration_s'], body['distance_km']) == (3, 6300, 8.0)


def test_without_cardio_the_figures_are_missing_and_not_zero(member_client, engine, client_factory):
    assert client_factory().get(CARDIO).status_code == 401
    sessions(member_client, engine, 1, 2)
    body = member_client.get(CARDIO).json()
    assert len(body['weeks']) == 12
    assert all((w['sessions'], w['duration_s'], w['distance_km']) == (0, None, None) for w in body['weeks'])
    assert (body['sessions'], body['duration_s'], body['distance_km']) == (0, None, None)
