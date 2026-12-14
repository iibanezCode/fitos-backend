from uuid import uuid5

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from datetime import datetime, timedelta, timezone
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session

from app.catalog.seed import CARDIO, NAMESPACE
from app.name_key import name_key
from app.models import Exercise, Member, WorkoutCardioEntry, WorkoutSession
from test_migrations import catalog_database
from tests.test_acc_profile import profile, signed_in
from tests.test_his import LIST, add_cardio, email_of
from tests.test_rtn import headers
from tests.test_ses import other_member, start
from tests.test_rtn import create

TABLES = ('exercises', 'routines', 'routine_exercises', 'workout_sessions', 'workout_session_exercises', 'workout_session_sets')
M1 = '1' * 32
ROUTINE, DONE, DRAFT, CUSTOM = '3' * 32, '4' * 32, '5' * 32, 'c' * 32


def rows(conn, tables=TABLES):
    return {t: [dict(r) for r in conn.execute(text(f'select * from {t} order by id')).mappings()] for t in tables}


def strength_data(engine):
    """A custom strength exercise, a strength routine, a finished session and a draft, on a database before cardio."""
    with engine.begin() as conn:
        ids = [r[0] for r in conn.execute(text("select id from exercises where member_id is null order by slug limit 2"))]
        conn.execute(text("insert into exercises (id, name, name_key, member_id) values (:id, 'Remo', 'remo', :m)"), {'id': CUSTOM, 'm': M1})
        conn.execute(text("insert into routines (id, member_id, name, notes, created_at) values (:r, :m, 'Old', 'n', '2026-01-01')"), {'r': ROUTINE, 'm': M1})
        conn.execute(text("insert into routine_exercises (id, routine_id, position, exercise_id, target_sets, target_reps, notes) values (:id, :r, 0, :e, 3, 8, 'x')"), {'id': '6' * 32, 'r': ROUTINE, 'e': ids[0]})
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at, finished_at) values (:id, :m, :r, 'Old', '2026-01-01', '2026-01-02')"), {'id': DONE, 'm': M1, 'r': ROUTINE})
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at, draft_of) values (:id, :m, :r, 'Old', '2026-01-03', :m)"), {'id': DRAFT, 'm': M1, 'r': ROUTINE})
        for n, (session, exercise) in enumerate(((DONE, ids[0]), (DRAFT, CUSTOM))):
            conn.execute(text("insert into workout_session_exercises (id, session_id, position, exercise_id) values (:id, :s, 0, :e)"), {'id': f'{n + 7}' * 32, 's': session, 'e': exercise})
            conn.execute(text("insert into workout_session_sets (id, session_exercise_id, position, target_reps, weight_kg, reps, completed) values (:id, :se, 0, 8, 50, 8, 1)"), {'id': f'{n + 7}a' * 16, 'se': f'{n + 7}' * 32})


def running(conn):
    return conn.execute(text("select id from exercises where slug = 'running'")).scalar_one()


def cardio_data(conn, deleted=False):
    """A custom cardio exercise (archived), a cardio routine with targets, and a cardio session with two entries."""
    cycling = conn.execute(text("select id from exercises where slug = 'cycling'")).scalar_one()
    conn.execute(text("insert into exercises (id, name, name_key, member_id, kind, archived_at) values ('d1' || substr(:m, 3), 'Spinning', 'spinning', :m, 'cardio', '2026-01-04')"), {'m': M1})
    conn.execute(text("insert into routines (id, member_id, name, notes, created_at, kind) values ('e' || substr(:m, 2), :m, 'Rodaje', null, '2026-01-01', 'cardio')"), {'m': M1})
    conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at, finished_at, kind, deleted_at) values (:id, :m, null, 'Cardio 5 ene', '2026-01-05', '2026-01-05', 'cardio', :d)"),
                 {'id': 'f' * 32, 'm': M1, 'd': '2026-01-06' if deleted else None})
    for n, (exercise, duration, distance) in enumerate(((running(conn), 1200, 5), (cycling, 900, None))):
        conn.execute(text("insert into workout_cardio_entries (id, session_id, position, exercise_id, duration_s, distance_km) values (:id, :s, :p, :e, :d, :k)"),
                     {'id': f'{n + 1}' * 32, 's': 'f' * 32, 'p': n, 'e': exercise, 'd': duration, 'k': distance})


def test_the_migration_keeps_existing_data_and_prepares_cardio(tmp_path, monkeypatch):
    config, engine, _ = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, '0020_reports')
    strength_data(engine)
    with engine.connect() as conn:
        before = rows(conn)
    command.upgrade(config, 'head')
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ['0023_professional_collaboration']
    assert script.get_revision('0021_cardio').down_revision == '0020_reports'
    with engine.connect() as conn:
        after = rows(conn)
        for table in TABLES:
            kept = [r for r in after[table] if r['id'] in {x['id'] for x in before[table]}]
            assert len(kept) == len(before[table]), table
            for old, new in zip(before[table], kept):
                assert {k: new[k] for k in old} == old, table
        assert all(r['kind'] == 'strength' for t in ('routines', 'workout_sessions') for r in after[t])
        assert all(r['target_duration_s'] is None and r['target_distance_km'] is None for r in after['routine_exercises'])
        assert [r['kind'] for r in after['exercises']].count('strength') == 61
        cardio = {r['slug']: r for r in after['exercises'] if r['kind'] == 'cardio'}
        assert set(cardio) == {c['slug'] for c in CARDIO} and len(cardio) == 6
        for item in CARDIO:
            row = cardio[item['slug']]
            assert row['id'].replace('-', '') == uuid5(NAMESPACE, item['slug']).hex
            assert row['name'] == item['name'] and row['name_key'] == name_key(item['name'])
            assert row['member_id'] is None and row['muscle_group'] is None and row['equipment'] is None
            assert row['archived_at'] is None and row['created_at'] is None and row['updated_at'] is None
        assert {r['name_key'] for r in after['exercises'] if r['member_id'] == M1} == {'remo'}
        assert cardio['rowing']['name'] == 'Remo'
        schema = inspect(engine)
        routine_items = {c['name']: c for c in schema.get_columns('routine_exercises')}
        assert routine_items['target_sets']['nullable'] and routine_items['target_reps']['nullable']
        assert ('routine_id', 'position') in {tuple(i['column_names']) for i in schema.get_indexes('routine_exercises') if i['unique']}
        entry_columns = {c['name'] for c in schema.get_columns('workout_cardio_entries')}
        assert entry_columns == {'id', 'session_id', 'position', 'exercise_id', 'duration_s', 'distance_km', 'avg_hr', 'notes',
                                 'target_duration_s', 'target_distance_km', 'running_since'}
        assert not any('pace' in c for c in entry_columns)
    with engine.begin() as conn:
        cycling = conn.execute(text("select id from exercises where slug = 'cycling'")).scalar_one()
        run = running(conn)
        conn.execute(text("insert into routines (id, member_id, name, created_at, kind) values (:id, :m, 'Rodaje', '2026-01-07', 'cardio')"), {'id': 'a1' * 16, 'm': M1})
        conn.execute(text("insert into routine_exercises (id, routine_id, position, exercise_id, target_duration_s, target_distance_km) values (:id, :r, 0, :e, 1800, 5.25)"), {'id': 'a2' * 16, 'r': 'a1' * 16, 'e': run})
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at, finished_at, kind) values (:id, :m, null, 'Cardio 8 ene', '2026-01-08', '2026-01-08', 'cardio')"), {'id': 'a3' * 16, 'm': M1})
        for n, (exercise, duration, distance) in enumerate(((run, 1200, 5.0), (cycling, 900, None))):
            conn.execute(text("insert into workout_cardio_entries (id, session_id, position, exercise_id, duration_s, distance_km, avg_hr, notes) values (:id, :s, :p, :e, :d, :k, 140, 'ok')"),
                         {'id': f'b{n}' * 16, 's': 'a3' * 16, 'p': n, 'e': exercise, 'd': duration, 'k': distance})
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at, draft_of, kind) values (:id, :m, null, 'Cardio', '2026-01-09', :m2, 'cardio')"), {'id': 'a4' * 16, 'm': M1, 'm2': 'f' * 32})
        conn.execute(text("insert into workout_cardio_entries (id, session_id, position, exercise_id, duration_s, running_since) values (:id, :s, 0, :e, null, '2026-01-09 10:00:00')"), {'id': 'b2' * 16, 's': 'a4' * 16, 'e': run})
    with engine.connect() as conn:
        assert conn.execute(text('select count(*) from workout_cardio_entries')).scalar_one() == 3
        assert conn.execute(text("select running_since from workout_cardio_entries where duration_s is null")).scalar_one() is not None
    engine.dispose()


def test_the_migration_can_be_downgraded_and_upgraded_again(tmp_path, monkeypatch):
    config, engine, _ = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    strength_data(engine)
    with engine.connect() as conn:
        before = rows(conn)
    command.downgrade(config, '0020_reports')
    with engine.connect() as conn:
        schema = inspect(engine)
        assert 'workout_cardio_entries' not in schema.get_table_names()
        assert 'kind' not in {c['name'] for c in schema.get_columns('routines')}
        assert 'kind' not in {c['name'] for c in schema.get_columns('workout_sessions')}
        items = {c['name']: c for c in schema.get_columns('routine_exercises')}
        assert not items['target_sets']['nullable'] and not items['target_reps']['nullable']
        assert {c['name'] for c in schema.get_columns('routine_exercises')} == {'id', 'routine_id', 'position', 'exercise_id', 'target_sets', 'target_reps', 'notes'}
        assert conn.execute(text("select count(*) from exercises where kind = 'cardio'")).scalar_one() == 0
        assert conn.execute(text('select count(*) from exercises')).scalar_one() == 61
        assert conn.execute(text('select version_num from alembic_version')).scalar_one() == '0020_reports'
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert rows(conn) == before
    with engine.begin() as conn:
        cardio_data(conn, deleted=True)
    with engine.connect() as conn:
        held = rows(conn, TABLES + ('workout_cardio_entries',))
    command.downgrade(config, '0021_cardio')  # step past 0022_body_goal so only the 0021 guard is tested
    with pytest.raises(RuntimeError) as error:
        command.downgrade(config, '0020_reports')
    message = str(error.value)
    assert ('1 cardio exercise(s) of members' in message and '1 cardio routine(s)' in message and '1 cardio session(s)' in message
            and '2 cardio entr' in message)
    with engine.connect() as conn:
        assert rows(conn, TABLES + ('workout_cardio_entries',)) == held
        assert conn.execute(text('select version_num from alembic_version')).scalar_one() == '0021_cardio'
    engine.dispose()
    # a strength routine item that points at a catalog cardio exercise also blocks the downgrade
    (tmp_path / 'other').mkdir()
    config, engine, _ = catalog_database(tmp_path / 'other', monkeypatch)
    command.upgrade(config, 'head')
    with engine.begin() as conn:
        conn.execute(text("insert into routines (id, member_id, name, created_at) values (:r, :m, 'Old', '2026-01-01')"), {'r': ROUTINE, 'm': M1})
        conn.execute(text("insert into routine_exercises (id, routine_id, position, exercise_id, target_sets, target_reps) values (:id, :r, 0, :e, 3, 8)"), {'id': '6' * 32, 'r': ROUTINE, 'e': running(conn)})
    command.downgrade(config, '0021_cardio')  # step past 0022_body_goal so only the 0021 guard is tested
    with pytest.raises(RuntimeError) as error:
        command.downgrade(config, '0020_reports')
    assert '1 routine item(s)' in str(error.value)
    with engine.connect() as conn:
        assert conn.execute(text('select version_num from alembic_version')).scalar_one() == '0021_cardio'
        assert conn.execute(text("select count(*) from exercises where kind = 'cardio'")).scalar_one() == 6
    engine.dispose()


ROUTE = '/api/sessions/cardio'


@pytest.fixture
def cardio_client(client, outbox, seeded, fake_clock):
    fake_clock.value = datetime(2026, 12, 11, 9, 30, tzinfo=timezone.utc)
    signed_in(client, outbox)
    return client


def eid(client, name, kind='cardio'):
    return next(e['id'] for e in client.get('/api/exercises', params={'q': name, 'kind': kind}).json() if e['name'] == name)


def post(client, entries, **extra):
    return client.post(ROUTE, json={'entries': entries, **extra}, headers=headers(client))


def entry(client, name='Correr', duration_s=1800, **extra):
    return {'exercise_id': eid(client, name), 'duration_s': duration_s, **extra}


def count(engine):
    with Session(engine) as db:
        return len(db.scalars(select(WorkoutSession).where(WorkoutSession.kind == 'cardio')).all())


def error(response, status=422):
    assert response.status_code == status, response.text
    return response.json()['error']


def test_a_member_logs_a_5_km_run_by_hand(cardio_client):
    result = post(cardio_client, [entry(cardio_client, distance_km=5, avg_hr=150)])
    assert result.status_code == 201, result.text
    body = result.json()
    session = body['session']
    assert session['kind'] == 'cardio' and session['routine_name'] == 'Cardio 11 dic' and session['free'] is True
    assert session['started_at'].startswith('2026-12-11T09:00:00') and session['finished_at'].startswith('2026-12-11T09:30:00')
    assert body['summary'] == {'kind': 'cardio', 'duration_s': 1800, 'distance_km': 5.0, 'entries': 1, 'pace_s_per_km': 360}
    assert session['entries'][0]['avg_hr'] == 150 and session['exercises'] == []
    assert cardio_client.get(LIST).json()['items'][0]['id'] == session['id']


def test_a_cardio_entry_can_omit_the_distance(cardio_client):
    result = post(cardio_client, [entry(cardio_client, 'Elíptica', 2700)])
    assert result.status_code == 201, result.text
    body = result.json()
    assert (body['summary']['distance_km'], body['summary']['pace_s_per_km']) == (None, None)
    row = body['session']['entries'][0]
    assert (row['distance_km'], row['pace_s_per_km'], row['avg_hr']) == (None, None, None)
    assert body['session']['distance_km'] is None and body['session']['pace_s_per_km'] is None


def test_a_session_holds_several_ordered_entries(cardio_client):
    result = post(cardio_client, [entry(cardio_client, 'Correr', 1200, distance_km=3.5), entry(cardio_client, 'Caminar', 600)])
    assert result.status_code == 201, result.text
    body = result.json()
    assert [e['name'] for e in body['session']['entries']] == ['Correr', 'Caminar']
    assert body['summary'] == {'kind': 'cardio', 'duration_s': 1800, 'distance_km': 3.5, 'entries': 2, 'pace_s_per_km': 343}


def rejects(client, engine, field_name, value, field, code, index=0):
    before = count(engine)
    failure = error(post(client, [entry(client, **({field_name: value} if field_name != 'duration_s' else {'duration_s': value}))]))
    assert failure['code'] == 'invalid_entry' and failure['entry_index'] == index
    assert failure['fields'] == [{'field': field, 'code': code}]
    assert count(engine) == before


def test_a_heart_rate_out_of_range_is_rejected(cardio_client, engine):
    for value, code in ((29, 'range'), (251, 'range'), (120.5, 'not_integer'), ('alta', 'not_integer')):
        rejects(cardio_client, engine, 'avg_hr', value, 'avg_hr', code)
    assert count(engine) == 0
    assert post(cardio_client, [entry(cardio_client, avg_hr=30)]).status_code == 201
    assert post(cardio_client, [entry(cardio_client, avg_hr=250)]).status_code == 201


def test_a_duration_out_of_range_is_rejected(cardio_client, engine):
    for value, code in ((59, 'range'), (86401, 'range'), (0, 'range')):
        rejects(cardio_client, engine, 'duration_s', value, 'duration_s', code)
    failure = error(post(cardio_client, [{'exercise_id': eid(cardio_client, 'Correr')}]))
    assert failure['fields'] == [{'field': 'duration_s', 'code': 'required'}] and count(engine) == 0
    assert post(cardio_client, [entry(cardio_client, duration_s=60)]).status_code == 201
    assert post(cardio_client, [entry(cardio_client, duration_s=86400, )], started_at='2026-12-10T08:00:00Z').status_code == 201


def test_a_distance_out_of_range_or_with_too_many_decimals_is_rejected(cardio_client, engine):
    for value, code in ((0, 'range'), (5.123, 'decimals'), (1000.01, 'range')):
        rejects(cardio_client, engine, 'distance_km', value, 'distance_km', code)
    assert count(engine) == 0
    assert post(cardio_client, [entry(cardio_client, distance_km=0.01)]).status_code == 201
    result = post(cardio_client, [entry(cardio_client, distance_km=1000)])
    assert result.status_code == 201 and result.json()['summary']['distance_km'] == 1000.0


def test_notes_are_limited_to_500_characters(cardio_client, engine):
    rejects(cardio_client, engine, 'notes', 'x' * 501, 'notes', 'too_long')
    ok = post(cardio_client, [entry(cardio_client, notes='x' * 500)])
    assert ok.status_code == 201 and len(ok.json()['session']['entries'][0]['notes']) == 500
    blank = post(cardio_client, [entry(cardio_client, notes='   ')])
    assert blank.status_code == 201 and blank.json()['session']['entries'][0]['notes'] is None


def test_the_start_of_a_session_logged_by_hand_is_limited(cardio_client, fake_clock, engine):
    for started in ('2026-12-11T10:15:00+01:00', '2026-11-10T09:00:00Z'):
        assert error(post(cardio_client, [entry(cardio_client)], started_at=started))['code'] == 'invalid_started_at'
    assert count(engine) == 0
    ok = post(cardio_client, [entry(cardio_client)], started_at='2026-12-09T18:00:00+01:00')
    assert ok.status_code == 201, ok.text
    assert ok.json()['session']['started_at'].startswith('2026-12-09T17:00:00')
    assert ok.json()['session']['routine_name'] == 'Cardio 9 dic'
    assert cardio_client.get(LIST).json()['items'][0]['id'] == ok.json()['session']['id']


def test_the_name_defaults_to_cardio_and_a_given_name_is_limited(cardio_client, engine):
    assert post(cardio_client, [entry(cardio_client)]).json()['session']['routine_name'] == 'Cardio 11 dic'
    named = post(cardio_client, [entry(cardio_client)], name=' Rodaje de domingo ')
    assert named.json()['session']['routine_name'] == 'Rodaje de domingo'
    before = count(engine)
    assert error(post(cardio_client, [entry(cardio_client)], name='x' * 81))['code'] == 'invalid_name'
    assert count(engine) == before


def test_a_cardio_session_accepts_only_cardio_exercises(cardio_client, client_factory, outbox, engine):
    with Session(engine) as db:
        mine = db.scalar(select(Member).where(Member.email == email_of(engine)))
        archived = Exercise(member_id=mine.id, name='Remo en el río', name_key='remo en el rio', kind='cardio',
                            archived_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        db.add(archived)
        db.commit()
        archived_id = str(archived.id)
    other = other_member(client_factory, outbox)
    foreign = other.post('/api/exercises', json={'name': 'Pista', 'kind': 'cardio'}, headers=headers(other))
    assert foreign.status_code == 201, foreign.text
    bench = eid(cardio_client, 'Press banca', 'strength')
    cases = [(bench, 'wrong_kind'), (archived_id, 'exercise_archived'), (foreign.json()['id'], 'unknown_exercise')]
    for identity, code in cases:
        failure = error(post(cardio_client, [{'exercise_id': identity, 'duration_s': 600}]))
        assert failure['code'] == code
        if code != 'unknown_exercise':
            assert failure['exercise_ids'] == [identity]
    assert error(post(cardio_client, []))['code'] == 'no_entries'
    assert count(engine) == 0
    assert post(cardio_client, [entry(cardio_client)]).status_code == 201


def test_logging_by_hand_does_not_touch_the_draft(cardio_client):
    from tests.test_ses import payload, save
    draft = start(cardio_client)
    for _ in range(2):
        data = payload(draft)
        draft = save(cardio_client, data).json()['draft']
    assert draft['version'] == 3
    assert post(cardio_client, [entry(cardio_client)]).status_code == 201
    saved = cardio_client.get('/api/sessions/draft')
    assert saved.status_code == 200 and saved.json()['draft'] == draft


def test_the_average_pace_is_calculated_and_not_stored(cardio_client, engine):
    identity = add_cardio(engine, email_of(engine), [('running', 1500, 5, None, None), ('walking', 1000, 3, None, None),
                                                    ('elliptical', 600, None, None, None)],
                          datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc))
    detail = cardio_client.get(LIST + '/' + identity).json()['session']
    assert [e['pace_s_per_km'] for e in detail['entries']] == [300, 333, None]
    assert (detail['pace_s_per_km'], detail['distance_km'], detail['duration_s']) == (313, 8.0, 3100)
    item = cardio_client.get(LIST).json()['items'][0]
    assert (item['pace_s_per_km'], item['distance_km'], item['duration_s']) == (313, 8.0, 3100)
    columns = [c.name for t in (WorkoutSession, WorkoutCardioEntry) for c in t.__table__.columns]
    assert not any('pace' in name for name in columns)


def test_the_distance_is_in_kilometers_whatever_the_weight_unit(cardio_client, engine):
    assert profile(cardio_client, units='lb').status_code == 200
    created = post(cardio_client, [entry(cardio_client, distance_km=5)]).json()
    assert created['session']['distance_km'] == 5.0 and created['summary']['distance_km'] == 5.0
    assert cardio_client.get(LIST + '/' + created['session']['id']).json()['session']['distance_km'] == 5.0
    assert cardio_client.get(LIST).json()['items'][0]['distance_km'] == 5.0
    assert cardio_client.get('/api/sessions/today').json()[0]['distance_km'] == 5.0


def test_another_member_cannot_reach_a_cardio_session_or_draft(cardio_client, client_factory, outbox, engine):
    email = email_of(engine)
    session = add_cardio(engine, email, [('running', 1800, 5, None, None)], datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc))
    add_cardio(engine, email, [('running', 600, None, None, None)], datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc), draft=True)
    other = other_member(client_factory, outbox)
    assert other.get(LIST + '/' + session).status_code == 404
    assert other.delete(LIST + '/' + session, headers=headers(other)).status_code == 404
    assert other.get('/api/sessions/draft').status_code == 204
    assert other.post('/api/sessions/draft/finish', json={'base_version': 1}, headers=headers(other)).status_code == 404
    assert other.get(LIST).json()['items'] == [] and other.get('/api/sessions/today').json() == []
    assert [i['id'] for i in cardio_client.get(LIST).json()['items']] == [session]


# --- cardio draft, stopwatch and finish (propose 07-manual-cardio, T05) ---
DRAFT = '/api/sessions/draft'
T0 = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)


def at(minutes, seconds=0):
    return T0 + timedelta(minutes=minutes, seconds=seconds)


def start_cardio(client, **body):
    result = client.post(DRAFT, json={'kind': 'cardio', **body}, headers=headers(client))
    assert result.status_code == 201, result.text
    return result.json()['draft']


def put_draft(client, version, entries, **extra):
    return client.put(DRAFT, json={'base_version': version, 'entries': entries, **extra}, headers=headers(client))


def timer(client, version, action, index=0):
    return client.post(DRAFT + '/timer', json={'base_version': version, 'action': action, 'entry_index': index},
                       headers=headers(client))


def read_draft(client):
    return client.get(DRAFT).json()['draft']


def finish_draft(client, version):
    return client.post(DRAFT + '/finish', json={'base_version': version}, headers=headers(client))


def insert_draft(engine, entries, email=None, version=1, started=T0, routine_name='Cardio 11 dic'):
    """A cardio draft by model; entries are (slug, duration_s, running_since, distance_km)."""
    with Session(engine) as db:
        member = db.scalar(select(Member).where(Member.email == email)) if email else db.scalar(select(Member))
        session = WorkoutSession(member_id=member.id, kind='cardio', routine_name=routine_name, started_at=started,
                                 draft_of=member.id, version=version)
        db.add(session)
        db.flush()
        for position, (slug, duration, running, distance) in enumerate(entries):
            db.add(WorkoutCardioEntry(session_id=session.id, position=position, duration_s=duration,
                                      running_since=running, distance_km=distance,
                                      exercise_id=db.scalar(select(Exercise.id).where(Exercise.slug == slug))))
        db.commit()


def test_a_member_starts_a_free_cardio_draft(cardio_client, fake_clock):
    fake_clock.value = at(0)
    draft = start_cardio(cardio_client)
    assert draft['kind'] == 'cardio' and draft['routine_id'] is None and draft['free'] is True
    assert draft['routine_name'] == 'Cardio 11 dic' and draft['entries'] == [] and draft['exercises'] == []
    assert draft['version'] == 1 and draft['server_now'].startswith('2026-12-11T10:00:00')
    assert read_draft(cardio_client) == draft


def test_a_cardio_routine_starts_a_draft_with_its_targets(cardio_client):
    from tests.test_rtn import cardio_body, post_routine
    routine = post_routine(cardio_client, cardio_body(cardio_client)).json()
    result = cardio_client.post(DRAFT, json={'routine_id': routine['id']}, headers=headers(cardio_client))
    assert result.status_code == 201, result.text
    draft = result.json()['draft']
    assert draft['kind'] == 'cardio' and draft['routine_name'] == 'Rodaje suave' and draft['routine_id'] == routine['id']
    assert [e['name'] for e in draft['entries']] == ['Correr', 'Caminar']
    assert [(e['target_duration_s'], e['target_distance_km']) for e in draft['entries']] == [(1800, 5.0), (600, None)]
    assert all(e['duration_s'] is None and e['running_since'] is None for e in draft['entries'])


def test_a_cardio_draft_saves_its_entries_and_name(cardio_client):
    from tests.test_rtn import cardio_body, post_routine
    draft = start_cardio(cardio_client)
    saved = put_draft(cardio_client, 1, [entry(cardio_client, duration_s=None, distance_km=5, avg_hr=150, notes=' Buen ritmo ')],
                      name='Rodaje de tarde')
    assert saved.status_code == 200, saved.text
    body = saved.json()['draft']
    assert body['version'] == 2 and body['routine_name'] == 'Rodaje de tarde'
    row = body['entries'][0]
    assert (row['name'], row['duration_s'], row['distance_km'], row['avg_hr'], row['notes']) == ('Correr', None, 5.0, 150, 'Buen ritmo')
    assert cardio_client.delete(DRAFT, headers=headers(cardio_client)).status_code == 204
    routine = post_routine(cardio_client, cardio_body(cardio_client)).json()
    cardio_client.post(DRAFT, json={'routine_id': routine['id']}, headers=headers(cardio_client))
    assert error(put_draft(cardio_client, 1, [], name='Otro'))['code'] == 'name_not_editable'


def test_the_name_of_a_free_cardio_draft_follows_the_name_rules(cardio_client):
    draft = start_cardio(cardio_client)
    for name in ('   ', 'x' * 81):
        assert error(put_draft(cardio_client, 1, [], name=name))['code'] == 'invalid_name'
    assert read_draft(cardio_client) == dict(draft, server_now=read_draft(cardio_client)['server_now'])


def test_a_stale_save_or_timer_action_of_a_cardio_draft_conflicts(cardio_client):
    start_cardio(cardio_client)
    assert put_draft(cardio_client, 1, [entry(cardio_client, duration_s=None)]).status_code == 200
    assert put_draft(cardio_client, 2, [entry(cardio_client, duration_s=None)], name='B').status_code == 200
    before = read_draft(cardio_client)
    assert before['version'] == 3
    for stale in (put_draft(cardio_client, 2, []), timer(cardio_client, 2, 'start')):
        failure = error(stale, 409)
        assert failure['code'] == 'version_conflict' and failure['draft']['version'] == 3
    assert read_draft(cardio_client) == dict(before, server_now=read_draft(cardio_client)['server_now'])


def test_the_stopwatch_starts_pauses_and_resumes_with_the_server_clock(cardio_client, engine, fake_clock):
    insert_draft(engine, [('running', None, None, None)])
    steps = [((0, 0), 'start', 2, (at(0), None)), ((12, 30), 'pause', 3, (None, 750)),
             ((20, 0), 'resume', 4, (at(20), 750)), ((30, 0), 'pause', 5, (None, 1350))]
    for (minutes, seconds), action, version, (since, duration) in steps:
        fake_clock.value = at(minutes, seconds)
        result = timer(cardio_client, version - 1, action)
        assert result.status_code == 200, result.text
        draft = result.json()['draft']
        row = draft['entries'][0]
        assert draft['version'] == version and row['duration_s'] == duration
        assert (row['running_since'] or '').startswith(since.strftime('%Y-%m-%dT%H:%M:%S') if since else '')
        assert (row['running_since'] is not None) == (since is not None)
        assert draft['server_now'].startswith(fake_clock.value.strftime('%Y-%m-%dT%H:%M:%S'))


def test_the_time_of_a_running_entry_comes_from_the_server_marks(cardio_client, engine, fake_clock):
    insert_draft(engine, [('running', None, T0, None)])
    fake_clock.value = at(5)
    row = read_draft(cardio_client)['entries'][0]
    assert row['running_since'].startswith('2026-12-11T10:00:00') and row['duration_s'] is None
    assert read_draft(cardio_client)['server_now'].startswith('2026-12-11T10:05:00')
    fake_clock.value = at(20)
    result = finish_draft(cardio_client, 1)
    assert result.status_code == 201, result.text
    assert [e['duration_s'] for e in result.json()['session']['entries']] == [1200]


def test_starting_another_entry_pauses_the_running_one(cardio_client, engine, fake_clock):
    insert_draft(engine, [('running', None, T0, None), ('walking', None, None, None)])
    fake_clock.value = at(10)
    draft = timer(cardio_client, 1, 'start', 1).json()['draft']
    first, second = draft['entries']
    assert (first['duration_s'], first['running_since']) == (600, None)
    assert second['running_since'].startswith('2026-12-11T10:10:00') and second['duration_s'] is None
    assert [e['running_since'] is not None for e in draft['entries']] == [False, True]


def test_a_timer_action_that_does_not_apply_is_rejected(cardio_client, engine, fake_clock, client_factory, outbox):
    from tests.test_ses import other_member, start as start_strength
    from tests.test_rtn import create
    fake_clock.value = at(1)
    insert_draft(engine, [('running', None, None, None), ('walking', None, T0, None)])
    before = read_draft(cardio_client)
    for action, index in (('pause', 0), ('start', 1), ('resume', 0)):
        failure = error(timer(cardio_client, 1, action, index), 409)
        assert failure['code'] == 'invalid_timer_action' and failure['draft']['version'] == 1
    assert error(timer(cardio_client, 1, 'start', 5))['code'] == 'invalid_entry_index'
    assert error(timer(cardio_client, 1, 'start', -1))['code'] == 'invalid_entry_index'
    assert read_draft(cardio_client) == dict(before, server_now=read_draft(cardio_client)['server_now'])
    other = other_member(client_factory, outbox)
    strength = start_strength(other, create(other))
    assert error(timer(other, strength['version'], 'start'))['code'] == 'draft_kind_mismatch'
    assert read_draft(other)['version'] == strength['version']


def test_a_running_entry_keeps_its_timer_when_the_draft_is_saved(cardio_client, engine, fake_clock):
    insert_draft(engine, [('running', 600, T0, None)])
    fake_clock.value = at(1)
    saved = put_draft(cardio_client, 1, [entry(cardio_client, duration_s=5, distance_km=1.25)])
    assert saved.status_code == 200, saved.text
    row = saved.json()['draft']['entries'][0]
    assert row['distance_km'] == 1.25 and row['duration_s'] == 600 and row['running_since'].startswith('2026-12-11T10:00:00')
    assert error(put_draft(cardio_client, 2, []))['code'] == 'timer_running'
    assert error(put_draft(cardio_client, 2, [entry(cardio_client, 'Caminar')]))['code'] == 'timer_running'
    assert read_draft(cardio_client)['version'] == 2


def test_the_duration_can_be_adjusted_by_hand_after_stopping(cardio_client, engine, fake_clock):
    insert_draft(engine, [('running', 1350, None, None)])
    saved = put_draft(cardio_client, 1, [entry(cardio_client, duration_s=1500)])
    assert saved.json()['draft']['entries'][0]['duration_s'] == 1500
    assert read_draft(cardio_client)['entries'][0]['duration_s'] == 1500
    done = finish_draft(cardio_client, 2)
    assert done.status_code == 201, done.text
    assert done.json()['session']['duration_s'] == 1500 and done.json()['summary']['duration_s'] == 1500


def test_finishing_a_cardio_draft_returns_the_summary(cardio_client, engine, fake_clock):
    insert_draft(engine, [('running', 1800, None, 5), ('walking', None, at(30), None)])
    fake_clock.value = at(40)
    result = finish_draft(cardio_client, 1)
    assert result.status_code == 201, result.text
    body = result.json()
    assert body['session']['kind'] == 'cardio' and body['session']['id']
    assert [(e['name'], e['duration_s']) for e in body['session']['entries']] == [('Correr', 1800), ('Caminar', 600)]
    assert body['summary'] == {'kind': 'cardio', 'duration_s': 2400, 'distance_km': 5.0, 'entries': 2, 'pace_s_per_km': 360}
    assert cardio_client.get(DRAFT).status_code == 204
    with Session(engine) as db:
        assert [r.running_since for r in db.scalars(select(WorkoutCardioEntry))] == [None, None]
        assert db.scalar(select(WorkoutSession)).draft_of is None


def test_a_cardio_draft_without_a_valid_entry_cannot_finish(cardio_client, engine, fake_clock):
    fake_clock.value = at(5)
    cases = [([], 'no_entries', None), ([('running', 45, None, None)], 'invalid_entry', 'range'),
             ([('running', None, None, None)], 'invalid_entry', 'required')]
    for entries, code, field_code in cases:
        insert_draft(engine, entries)
        failure = error(finish_draft(cardio_client, 1))
        assert failure['code'] == code
        if field_code:
            assert failure['entry_index'] == 0 and failure['fields'] == [{'field': 'duration_s', 'code': field_code}]
        assert read_draft(cardio_client)['version'] == 1
        assert cardio_client.delete(DRAFT, headers=headers(cardio_client)).status_code == 204


def test_finishing_a_stale_cardio_draft_conflicts(cardio_client, engine):
    insert_draft(engine, [('running', 1800, None, None)], version=3)
    failure = error(finish_draft(cardio_client, 2), 409)
    assert failure['code'] == 'version_conflict' and failure['draft']['version'] == 3
    assert count(engine) == 1 and read_draft(cardio_client)['version'] == 3
    with Session(engine) as db:
        assert db.scalar(select(WorkoutSession).where(WorkoutSession.finished_at.is_not(None))) is None


def test_a_cardio_draft_can_be_discarded(cardio_client, engine, fake_clock):
    insert_draft(engine, [('running', 600, T0, None), ('walking', None, None, None)])
    assert cardio_client.delete(DRAFT, headers=headers(cardio_client)).status_code == 204
    assert cardio_client.get(DRAFT).status_code == 204
    with Session(engine) as db:
        assert db.scalars(select(WorkoutCardioEntry)).all() == [] and db.scalars(select(WorkoutSession)).all() == []
