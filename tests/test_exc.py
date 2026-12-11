import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.name_key import name_key
from test_migrations import catalog_database

TABLES = ('exercises', 'routines', 'routine_exercises', 'workout_sessions', 'workout_session_exercises', 'workout_session_sets')
M1, M2, ROUTINE, DONE, DRAFT = '1' * 32, '9' * 32, '3' * 32, '4' * 32, '5' * 32


def rows(conn, only=None):
    return {t: [dict(r) for r in conn.execute(text(f'select * from {t} order by id')).mappings()] for t in only or TABLES}


def seed_old(engine):
    """A routine, a finished session and a draft that reference seeded exercises, on revision 0014."""
    with engine.begin() as conn:
        ids = [r[0] for r in conn.execute(text('select id from exercises order by slug limit 2'))]
        conn.execute(text("insert into routines (id, member_id, name, notes, created_at) values (:r, :m, 'Old', 'n', '2026-01-01')"), {'r': ROUTINE, 'm': M1})
        conn.execute(text("insert into routine_exercises (id, routine_id, position, exercise_id, target_sets, target_reps, notes) values (:id, :r, 0, :e, 3, 8, 'x')"), {'id': '6' * 32, 'r': ROUTINE, 'e': ids[0]})
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at, finished_at) values (:id, :m, :r, 'Old', '2026-01-01', '2026-01-02')"), {'id': DONE, 'm': M1, 'r': ROUTINE})
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at, draft_of) values (:id, :m, :r, 'Old', '2026-01-03', :m)"), {'id': DRAFT, 'm': M1, 'r': ROUTINE})
        for n, (session, exercise) in enumerate(((DONE, ids[0]), (DRAFT, ids[1]))):
            conn.execute(text("insert into workout_session_exercises (id, session_id, position, exercise_id) values (:id, :s, 0, :e)"), {'id': f'{n + 7}' * 32, 's': session, 'e': exercise})
            conn.execute(text("insert into workout_session_sets (id, session_exercise_id, position, target_reps, weight_kg, reps, completed) values (:id, :se, 0, 8, 50, 8, 1)"), {'id': f'{n + 7}a' * 16, 'se': f'{n + 7}' * 32})


def add_member(conn, member, email):
    conn.execute(text("insert into members (id, email, password_hash, display_name, created_at) values (:id, :e, 'h', 'X', '2026-01-01')"), {'id': member, 'e': email})


def custom(conn, id_, member, name, archived=None):
    conn.execute(text("insert into exercises (id, name, name_key, member_id, archived_at) values (:id, :n, :k, :m, :a)"),
                 {'id': id_, 'n': name, 'k': name_key(name), 'm': member, 'a': archived})


def test_the_migration_keeps_existing_data_and_prepares_custom_exercises(tmp_path, monkeypatch):
    config, engine, _ = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, '0014_community_profile')
    seed_old(engine)
    with engine.connect() as conn:
        before = rows(conn)
    command.upgrade(config, 'head')
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ['0017_off_product_cache']
    assert script.get_revision('0015_custom_exercises').down_revision == '0014_community_profile'
    with engine.connect() as conn:
        after = rows(conn)
        for table in TABLES:
            if table != 'exercises':
                assert after[table] == before[table], table
        assert len(after['exercises']) == 60
        for old, new in zip(before['exercises'], after['exercises']):
            assert {k: new[k] for k in old} == old
            assert new['member_id'] is None and new['archived_at'] is None and new['kind'] == 'strength'
            assert new['name_key'] == name_key(old['name'])
        keys = {r['name']: r['name_key'] for r in after['exercises']}
        assert len(set(keys.values())) == 60
        assert keys['Extensión de tríceps'] == 'extension de triceps'
        assert keys['Pájaros'] == 'pajaros'
        assert keys['Jalón al pecho'] == 'jalon al pecho'
        assert keys['Press de pecho en máquina'] == 'press de pecho en maquina'
        columns = {c['name']: c for c in inspect(engine).get_columns('exercises')}
        assert all(columns[c]['nullable'] for c in ('slug', 'muscle_group', 'equipment', 'member_id', 'archived_at'))
        assert {c['name']: c for c in inspect(engine).get_columns('workout_sessions')}['routine_id']['nullable']
    with engine.begin() as conn:
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at) values (:id, :m, null, 'Entreno 11 dic', '2026-01-05')"), {'id': 'a' * 32, 'm': M1})
        add_member(conn, M2, 'two@example.com')
        custom(conn, 'b1' * 16, M1, 'Remo Pendlay')
        custom(conn, 'b2' * 16, M2, 'Remo  Pendlay')
        custom(conn, 'b3' * 16, M1, 'Press de banca')
        custom(conn, 'b4' * 16, M1, 'Press banca')
        custom(conn, 'b5' * 16, M1, 'Press banca inclinado', archived='2026-01-06')
    for member, name, archived in ((M1, 'remo PENDLAY', None), (M1, 'Press banca inclinado', None), (M2, 'Rémo Pendlay', '2026-01-06')):
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                custom(conn, 'c1' * 16, member, name, archived)
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(text("insert into exercises (id, slug, name, name_key) values (:id, 'dup', 'PRESS  BANCA', 'press banca')"), {'id': 'c2' * 16})
    with engine.connect() as conn:
        assert rows(conn, ('routines', 'routine_exercises', 'workout_session_sets'))['routines'] == before['routines']
    engine.dispose()


def test_the_migration_can_be_downgraded_and_upgraded_again(tmp_path, monkeypatch):
    config, engine, _ = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    with engine.begin() as conn:
        ids = [r[0] for r in conn.execute(text('select id from exercises order by slug limit 2'))]
        conn.execute(text("insert into routines (id, member_id, name, notes, created_at) values (:r, :m, 'Old', null, '2026-01-01')"), {'r': ROUTINE, 'm': M1})
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at, finished_at) values (:id, :m, :r, 'Old', '2026-01-01', '2026-01-02')"), {'id': DONE, 'm': M1, 'r': ROUTINE})
        conn.execute(text("insert into workout_session_exercises (id, session_id, position, exercise_id) values (:id, :s, 0, :e)"), {'id': '7' * 32, 's': DONE, 'e': ids[0]})
    with engine.connect() as conn:
        before = rows(conn)
    command.downgrade(config, '0014_community_profile')
    with engine.connect() as conn:
        assert {c['name'] for c in inspect(engine).get_columns('exercises')} == {'id', 'slug', 'name', 'muscle_group', 'equipment'}
        assert rows(conn)['workout_sessions'] == before['workout_sessions']
        assert [(r['id'], r['slug'], r['name']) for r in rows(conn)['exercises']] == [(r['id'], r['slug'], r['name']) for r in before['exercises']]
        assert not {c['name']: c for c in inspect(engine).get_columns('workout_sessions')}['routine_id']['nullable']
        assert {tuple(i['column_names']) for i in inspect(engine).get_indexes('exercises') if i['unique']} == {('name',), ('slug',)}
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert rows(conn) == before
    with engine.begin() as conn:
        add_member(conn, M2, 'two@example.com')
        custom(conn, 'b1' * 16, M2, 'Remo Pendlay')
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at) values (:id, :m, null, 'Entreno 11 dic', '2026-01-05')"), {'id': 'a' * 32, 'm': M1})
    with engine.connect() as conn:
        held = rows(conn)
    with pytest.raises(RuntimeError) as error:
        command.downgrade(config, '0014_community_profile')
    message = str(error.value)
    assert 'custom exercise' in message and 'free session' in message and '1 custom' in message and '1 free' in message
    with engine.connect() as conn:
        assert rows(conn) == held
        assert conn.execute(text('select version_num from alembic_version')).scalar_one() == '0015_custom_exercises'
    engine.dispose()
