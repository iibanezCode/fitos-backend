from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from app.config import settings
from app import migrate

def test_upgrade_keeps_existing_rows(tmp_path, monkeypatch):
    url = f'sqlite:///{tmp_path}/db.sqlite'
    monkeypatch.setattr(settings, 'database_url', url)
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text('create table other (value integer)'))
        conn.execute(text('insert into other values (42)'))
    command.upgrade(Config('alembic.ini'), 'head')
    with engine.connect() as conn:
        assert conn.execute(text('select value from other')).scalar_one() == 42
    assert {'members', 'sessions', 'email_tokens'} <= set(inspect(engine).get_table_names())

def test_upgrade_downgrade_upgrade(tmp_path, monkeypatch):
    url = f'sqlite:///{tmp_path}/db.sqlite'
    monkeypatch.setattr(settings, 'database_url', url)
    config = Config('alembic.ini')
    command.upgrade(config, 'head')
    command.downgrade(config, 'base')
    assert 'members' not in inspect(create_engine(url)).get_table_names()
    command.upgrade(config, 'head')
    assert 'members' in inspect(create_engine(url)).get_table_names()

def test_migrate_retries_until_database_is_ready(monkeypatch):
    calls = []
    def upgrade(*args):
        calls.append(1)
        if len(calls) < 3: raise OSError('not ready')
    monkeypatch.setattr(migrate.command, 'upgrade', upgrade)
    monkeypatch.setattr(migrate.time, 'sleep', lambda _: None)
    migrate.migrate()
    assert len(calls) == 3


def test_profile_migration_defaults_existing_rows(tmp_path, monkeypatch):
    url = f'sqlite:///{tmp_path}/profile.sqlite'
    monkeypatch.setattr(settings, 'database_url', url)
    config = Config('alembic.ini')
    command.upgrade(config, '0001_identity')
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("insert into members (id, email, password_hash, display_name, created_at) values (:id, 'old@example.com', 'hash', 'Old name', '2026-01-01')"), {'id': '1' * 32})
        conn.execute(text("insert into sessions (id, member_id, token_hash, rotated_at, created_at, expires_at) values (:id, :member, 'token-hash', '2026-01-01', '2026-01-01', '2026-02-01')"), {'id': '2' * 32, 'member': '1' * 32})
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert conn.execute(text('select email, display_name, timezone, units, theme from members')).one() == ('old@example.com', 'Old name', 'Europe/Madrid', 'kg', 'light')
        assert conn.execute(text('select token_hash, device, created_at from sessions')).one() == ('token-hash', None, '2026-01-01')
    engine.dispose()


def test_profile_migration_downgrade_and_upgrade(tmp_path, monkeypatch):
    url = f'sqlite:///{tmp_path}/profile.sqlite'
    monkeypatch.setattr(settings, 'database_url', url)
    config = Config('alembic.ini')
    command.upgrade(config, 'head')
    command.downgrade(config, '0001_identity')
    engine = create_engine(url)
    assert not {'timezone', 'units', 'theme'} & {col['name'] for col in inspect(engine).get_columns('members')}
    assert 'device' not in {col['name'] for col in inspect(engine).get_columns('sessions')}
    command.upgrade(config, 'head')
    assert {'timezone', 'units', 'theme'} <= {col['name'] for col in inspect(engine).get_columns('members')}
    assert 'device' in {col['name'] for col in inspect(engine).get_columns('sessions')}
    engine.dispose()


CATALOG_TABLES = {'exercises', 'routines', 'routine_exercises', 'workout_sessions',
                  'workout_session_exercises', 'workout_session_sets'}


def catalog_database(tmp_path, monkeypatch):
    url = f'sqlite:///{tmp_path}/catalog.sqlite'
    monkeypatch.setattr(settings, 'database_url', url)
    config = Config('alembic.ini')
    command.upgrade(config, '0002_profile')
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("insert into members (id, email, password_hash, display_name, created_at) values (:id, 'old@example.com', 'hash', 'Old name', '2026-01-01')"), {'id': '1' * 32})
        conn.execute(text("insert into sessions (id, member_id, token_hash, rotated_at, created_at, expires_at) values (:id, :member, 'token-hash', '2026-01-01', '2026-01-01', '2026-02-01')"), {'id': '2' * 32, 'member': '1' * 32})
        before = {table: conn.execute(text(f'select * from {table}')).all() for table in ('members', 'sessions', 'email_tokens')}
    return config, engine, before


def test_catalog_migration_keeps_existing_members_and_seeds_the_catalog(tmp_path, monkeypatch):
    config, engine, before = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    assert CATALOG_TABLES <= set(inspect(engine).get_table_names())
    with engine.connect() as conn:
        for table, rows in before.items():
            assert conn.execute(text(f'select * from {table}')).all() == rows
        assert conn.execute(text('select count(*), count(distinct slug), count(distinct name) from exercises')).one() == (60, 60, 60)
        for table in CATALOG_TABLES - {'exercises'}:
            assert conn.execute(text(f'select count(*) from {table}')).scalar_one() == 0
    engine.dispose()


def test_catalog_migration_seed_matches_the_seed_module(tmp_path, monkeypatch):
    from uuid import uuid5
    from sqlalchemy.orm import Session
    from app.models import Base, Exercise
    from app.catalog.seed import SEED, NAMESPACE
    config, engine, _ = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    with Session(engine) as db:
        actual = {row.slug: (row.id, row.name, row.muscle_group, row.equipment) for row in db.query(Exercise)}
    assert actual == {r['slug']: (uuid5(NAMESPACE, r['slug']), r['name'], r['muscle_group'], r['equipment']) for r in SEED}
    schema = inspect(engine)
    for table in CATALOG_TABLES:
        assert {c['name'] for c in schema.get_columns(table)} == set(Base.metadata.tables[table].columns.keys())
    assert {tuple(i['column_names']) for i in schema.get_indexes('exercises') if i['unique']} == {('name',), ('slug',)}
    assert ('routine_id', 'position') in {tuple(i['column_names']) for i in schema.get_indexes('routine_exercises') if i['unique']}
    engine.dispose()


def test_catalog_migration_downgrade_and_upgrade(tmp_path, monkeypatch):
    config, engine, before = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    command.downgrade(config, '0002_profile')
    assert not CATALOG_TABLES & set(inspect(engine).get_table_names())
    with engine.connect() as conn:
        for table, rows in before.items():
            assert conn.execute(text(f'select * from {table}')).all() == rows
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert conn.execute(text('select count(*) from exercises')).scalar_one() == 60
    engine.dispose()



def draft_database(tmp_path, monkeypatch):
    config, engine, _ = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, '0003_catalog_routines')
    with engine.begin() as conn:
        exercise = conn.execute(text('select id from exercises limit 1')).scalar_one()
        conn.execute(text("insert into routines (id, member_id, name, notes, created_at) values (:id, :member, 'Old routine', 'Routine note', '2026-01-01')"), {'id': '3'*32, 'member': '1'*32})
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at, finished_at, deleted_at) values (:id, :member, :routine, 'Old routine', '2026-01-01', '2026-01-02', null)"), {'id': '4'*32, 'member': '1'*32, 'routine': '3'*32})
        conn.execute(text("insert into workout_session_exercises (id, session_id, position, exercise_id, notes) values (:id, :session, 0, :exercise, 'Old note')"), {'id': '5'*32, 'session': '4'*32, 'exercise': exercise})
        conn.execute(text("insert into workout_session_sets (id, session_exercise_id, position, target_reps, weight_kg, reps, completed) values (:id, :exercise, 0, 8, 42.5, 7, true)"), {'id': '6'*32, 'exercise': '5'*32})
        before = {table: [dict(row) for row in conn.execute(text(f'select * from {table}')).mappings()] for table in ('members', 'routines', 'workout_sessions', 'workout_session_exercises', 'workout_session_sets')}
    return config, engine, before


def test_draft_migration_keeps_existing_sessions(tmp_path, monkeypatch):
    config, engine, before = draft_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        for table, rows in before.items():
            actual = [dict(row) for row in conn.execute(text(f'select * from {table}')).mappings()]
            assert [{k: row[k] for k in rows[0]} for row in actual] == rows
        assert conn.execute(text('select version, draft_of from workout_sessions')).one() == (1, None)
    engine.dispose()


def test_draft_migration_allows_one_draft_per_member(tmp_path, monkeypatch):
    import pytest
    from sqlalchemy.exc import IntegrityError
    config, engine, _ = draft_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    insert = text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at, draft_of) values (:id, :member, :routine, 'Draft', '2026-01-01', :owner)")
    with engine.begin() as conn:
        for identity, owner in [('7'*32, None), ('8'*32, None), ('9'*32, '1'*32)]:
            conn.execute(insert, {'id': identity, 'member': '1'*32, 'routine': '3'*32, 'owner': owner})
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(insert, {'id': 'a'*32, 'member': '1'*32, 'routine': '3'*32, 'owner': '1'*32})
    with engine.connect() as conn:
        assert conn.execute(text('select count(*) from workout_sessions')).scalar_one() == 4
    engine.dispose()


def test_draft_migration_downgrade_and_upgrade(tmp_path, monkeypatch):
    config, engine, before = draft_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    with engine.begin() as conn:
        conn.execute(text('update workout_session_sets set target_reps = null'))
        conn.execute(text("insert into workout_session_sets (id, session_exercise_id, position, target_reps, reps, completed) values (:id, :exercise, 1, null, null, false)"), {'id': '7'*32, 'exercise': '5'*32})
    command.downgrade(config, '0003_catalog_routines')
    with engine.connect() as conn:
        assert conn.execute(text('select target_reps from workout_session_sets order by position')).scalars().all() == [7, 1]
        assert conn.execute(text('select count(*) from workout_sessions')).scalar_one() == 1
        for table in ('members', 'routines', 'workout_sessions', 'workout_session_exercises'):
            assert [dict(row) for row in conn.execute(text(f'select * from {table}')).mappings()] == before[table]
    assert not {'version', 'draft_of'} & {c['name'] for c in inspect(engine).get_columns('workout_sessions')}
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert conn.execute(text('select version, draft_of from workout_sessions')).one() == (1, None)
        assert conn.execute(text('select target_reps from workout_session_sets order by position')).scalars().all() == [7, 1]
    engine.dispose()


def nutrition_database(tmp_path, monkeypatch):
    url = f'sqlite:///{tmp_path}/nutrition.sqlite'
    monkeypatch.setattr(settings, 'database_url', url)
    config = Config('alembic.ini')
    command.upgrade(config, '0004_session_drafts')
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("insert into members (id, email, password_hash, created_at) values (:id, 'old@example.com', 'hash', '2026-01-01')"), {'id': '1'*32})
        conn.execute(text("insert into sessions (id, member_id, token_hash, rotated_at, created_at, expires_at) values (:id, :member, 'token', '2026-01-01', '2026-01-01', '2026-02-01')"), {'id': '2'*32, 'member': '1'*32})
        conn.execute(text("insert into email_tokens (id, member_id, purpose, token_hash, expires_at, created_at) values (:id, :member, 'verify', 'email-token', '2026-02-01', '2026-01-01')"), {'id': '3'*32, 'member': '1'*32})
        exercise = conn.execute(text('select id from exercises limit 1')).scalar_one()
        conn.execute(text("insert into routines (id, member_id, name, created_at) values (:id, :member, 'Old', '2026-01-01')"), {'id': '4'*32, 'member': '1'*32})
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at) values (:id, :member, :routine, 'Old', '2026-01-01')"), {'id': '5'*32, 'member': '1'*32, 'routine': '4'*32})
        before = {table: [tuple(row) for row in conn.execute(text(f'select * from {table}'))]
                  for table in ('members', 'sessions', 'email_tokens', 'workout_sessions')}
    return config, engine, before


def test_nutrition_migration_keeps_existing_members(tmp_path, monkeypatch):
    from app.models import NutritionFood, NutritionMeal
    config, engine, before = nutrition_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    inspector = inspect(engine)
    for model in (NutritionFood, NutritionMeal):
        table = model.__tablename__
        assert table in inspector.get_table_names()
        columns = {column['name']: column for column in inspector.get_columns(table)}
        assert set(columns) == set(model.__table__.columns.keys())
        assert {key: value['nullable'] for key, value in columns.items()} == {column.name: column.nullable for column in model.__table__.columns}
    assert ('member_id', 'position') in {tuple(i['column_names']) for i in inspector.get_indexes('nutrition_meals') if i['unique']}
    with engine.connect() as conn:
        for table, rows in before.items():
            assert [tuple(row) for row in conn.execute(text(f'select * from {table}'))] == rows
        for table in ('nutrition_foods', 'nutrition_meals'):
            assert conn.execute(text(f'select count(*) from {table}')).scalar_one() == 0
    engine.dispose()


def test_nutrition_migration_downgrade_and_upgrade(tmp_path, monkeypatch):
    config, engine, before = nutrition_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    command.downgrade(config, '0004_session_drafts')
    assert not {'nutrition_foods', 'nutrition_meals'} & set(inspect(engine).get_table_names())
    command.upgrade(config, 'head')
    assert {'nutrition_foods', 'nutrition_meals'} <= set(inspect(engine).get_table_names())
    with engine.connect() as conn:
        for table, rows in before.items():
            assert [tuple(row) for row in conn.execute(text(f'select * from {table}'))] == rows
    engine.dispose()


def test_entries_migration_keeps_existing_rows(tmp_path, monkeypatch):
    from app.models import NutritionEntry
    config, engine, _ = nutrition_database(tmp_path, monkeypatch)
    command.upgrade(config, '0005_nutrition')
    with engine.begin() as conn:
        conn.execute(text("insert into nutrition_foods (id, member_id, name, basis, kcal, protein, carbs, fat, source, created_at) values (:id, :member, 'Old food', 'g', 100, 1, 2, 3, 'manual', '2026-01-01')"), {'id': '6'*32, 'member': '1'*32})
        conn.execute(text("insert into nutrition_meals (id, member_id, name, position) values (:id, :member, 'Old meal', 0)"), {'id': '7'*32, 'member': '1'*32})
        before = {name: conn.execute(text(f'select * from {name}')).all() for name in ('members', 'nutrition_foods', 'nutrition_meals')}
    command.upgrade(config, 'head')
    inspector = inspect(engine)
    columns = {col['name']: col for col in inspector.get_columns('nutrition_entries')}
    assert set(columns) == set(NutritionEntry.__table__.columns.keys())
    assert {key: value['nullable'] for key, value in columns.items()} == {col.name: col.nullable for col in NutritionEntry.__table__.columns}
    assert {tuple(i['column_names']) for i in inspector.get_indexes('nutrition_entries')} == {('member_id', 'date'), ('meal_id',)}
    assert {fk['referred_table'] for fk in inspector.get_foreign_keys('nutrition_entries')} == {'members', 'nutrition_meals', 'nutrition_foods'}
    with engine.connect() as conn:
        for name, rows in before.items(): assert conn.execute(text(f'select * from {name}')).all() == rows
        assert conn.execute(text('select count(*) from nutrition_entries')).scalar_one() == 0
    engine.dispose()


def test_entries_migration_downgrade_and_upgrade(tmp_path, monkeypatch):
    config, engine, _ = nutrition_database(tmp_path, monkeypatch)
    command.upgrade(config, '0005_nutrition')
    with engine.begin() as conn:
        conn.execute(text("insert into nutrition_foods (id, member_id, name, basis, kcal, protein, carbs, fat, source, created_at) values (:id, :member, 'Old food', 'g', 100, 1, 2, 3, 'manual', '2026-01-01')"), {'id': '6'*32, 'member': '1'*32})
        conn.execute(text("insert into nutrition_meals (id, member_id, name, position) values (:id, :member, 'Old meal', 0)"), {'id': '7'*32, 'member': '1'*32})
        before = {name: conn.execute(text(f'select * from {name}')).all() for name in ('members', 'nutrition_foods', 'nutrition_meals')}
    command.upgrade(config, 'head')
    command.downgrade(config, '0005_nutrition')
    tables = set(inspect(engine).get_table_names())
    assert 'nutrition_entries' not in tables and {'nutrition_foods', 'nutrition_meals'} <= tables
    with engine.connect() as conn:
        for name, rows in before.items(): assert conn.execute(text(f'select * from {name}')).all() == rows
    command.upgrade(config, 'head')
    assert 'nutrition_entries' in inspect(engine).get_table_names()
    with engine.connect() as conn:
        for name, rows in before.items(): assert conn.execute(text(f'select * from {name}')).all() == rows
    engine.dispose()
