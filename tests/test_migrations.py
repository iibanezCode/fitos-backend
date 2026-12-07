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
