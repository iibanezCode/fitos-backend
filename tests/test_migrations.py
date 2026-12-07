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
