from uuid import uuid5

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from app.catalog.seed import CARDIO, NAMESPACE
from app.name_key import name_key
from test_migrations import catalog_database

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
    assert script.get_heads() == ['0021_cardio']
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
    with pytest.raises(RuntimeError) as error:
        command.downgrade(config, '0020_reports')
    assert '1 routine item(s)' in str(error.value)
    with engine.connect() as conn:
        assert conn.execute(text('select version_num from alembic_version')).scalar_one() == '0021_cardio'
        assert conn.execute(text("select count(*) from exercises where kind = 'cardio'")).scalar_one() == 6
    engine.dispose()
