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
