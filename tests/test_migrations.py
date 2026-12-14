from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect, text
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


def star(conn, table):
    # Columns that existed before 0021_cardio and 0023: kind, account_type and specialty are new and compared by their own tests.
    return ', '.join(c['name'] for c in inspect(conn).get_columns(table) if c['name'] not in ('kind', 'account_type', 'specialty')) or '*'


def columns(conn, name):
    return FOOD_COLUMNS if name == 'nutrition_foods' else star(conn, name)


FOOD_COLUMNS = 'id, member_id, name, basis, kcal, protein, carbs, fat, fiber, serving_size, source, created_at'


def catalog_database(tmp_path, monkeypatch):
    url = f'sqlite:///{tmp_path}/catalog.sqlite'
    monkeypatch.setattr(settings, 'database_url', url)
    config = Config('alembic.ini')
    command.upgrade(config, '0002_profile')
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("insert into members (id, email, password_hash, display_name, created_at) values (:id, 'old@example.com', 'hash', 'Old name', '2026-01-01')"), {'id': '1' * 32})
        conn.execute(text("insert into sessions (id, member_id, token_hash, rotated_at, created_at, expires_at) values (:id, :member, 'token-hash', '2026-01-01', '2026-01-01', '2026-02-01')"), {'id': '2' * 32, 'member': '1' * 32})
        before = {table: conn.execute(text(f'select {star(conn, table)} from {table}')).all() for table in ('members', 'sessions', 'email_tokens')}
    return config, engine, before


def test_catalog_migration_keeps_existing_members_and_seeds_the_catalog(tmp_path, monkeypatch):
    config, engine, before = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    assert CATALOG_TABLES <= set(inspect(engine).get_table_names())
    with engine.connect() as conn:
        for table, rows in before.items():
            assert conn.execute(text(f'select {star(conn, table)} from {table}')).all() == rows
        assert conn.execute(text('select count(*), count(distinct slug), count(distinct name) from exercises')).one() == (66, 66, 66)
        for table in CATALOG_TABLES - {'exercises'}:
            assert conn.execute(text(f'select count(*) from {table}')).scalar_one() == 0
    engine.dispose()


def test_catalog_migration_seed_matches_the_seed_module(tmp_path, monkeypatch):
    from uuid import uuid5
    from sqlalchemy.orm import Session
    from app.models import Base, Exercise
    from app.catalog.seed import SEED, CARDIO, NAMESPACE
    config, engine, _ = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    with Session(engine) as db:
        actual = {row.slug: (row.id, row.name, row.muscle_group, row.equipment) for row in db.query(Exercise)}
    assert actual == {r['slug']: (uuid5(NAMESPACE, r['slug']), r['name'], r['muscle_group'], r['equipment']) for r in SEED} | {r['slug']: (uuid5(NAMESPACE, r['slug']), r['name'], None, None) for r in CARDIO}
    schema = inspect(engine)
    for table in CATALOG_TABLES:
        assert {c['name'] for c in schema.get_columns(table)} == set(Base.metadata.tables[table].columns.keys())
    assert {tuple(i['column_names']) for i in schema.get_indexes('exercises') if i['unique']} == {('slug',), ('name_key',), ('member_id', 'name_key')}
    assert ('routine_id', 'position') in {tuple(i['column_names']) for i in schema.get_indexes('routine_exercises') if i['unique']}
    engine.dispose()


def test_catalog_migration_downgrade_and_upgrade(tmp_path, monkeypatch):
    config, engine, before = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    command.downgrade(config, '0002_profile')
    assert not CATALOG_TABLES & set(inspect(engine).get_table_names())
    with engine.connect() as conn:
        for table, rows in before.items():
            assert conn.execute(text(f'select {star(conn, table)} from {table}')).all() == rows
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert conn.execute(text('select count(*) from exercises')).scalar_one() == 66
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
        before = {table: [dict(row) for row in conn.execute(text(f'select {star(conn, table)} from {table}')).mappings()] for table in ('members', 'routines', 'workout_sessions', 'workout_session_exercises', 'workout_session_sets')}
    return config, engine, before


def test_draft_migration_keeps_existing_sessions(tmp_path, monkeypatch):
    config, engine, before = draft_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        for table, rows in before.items():
            actual = [dict(row) for row in conn.execute(text(f'select {star(conn, table)} from {table}')).mappings()]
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
            assert [dict(row) for row in conn.execute(text(f'select {star(conn, table)} from {table}')).mappings()] == before[table]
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
        before = {table: [tuple(row) for row in conn.execute(text(f'select {star(conn, table)} from {table}'))]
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
            assert [tuple(row) for row in conn.execute(text(f'select {star(conn, table)} from {table}'))] == rows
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
            assert [tuple(row) for row in conn.execute(text(f'select {star(conn, table)} from {table}'))] == rows
    engine.dispose()


def test_entries_migration_keeps_existing_rows(tmp_path, monkeypatch):
    from app.models import NutritionEntry
    config, engine, _ = nutrition_database(tmp_path, monkeypatch)
    command.upgrade(config, '0005_nutrition')
    with engine.begin() as conn:
        conn.execute(text("insert into nutrition_foods (id, member_id, name, basis, kcal, protein, carbs, fat, source, created_at) values (:id, :member, 'Old food', 'g', 100, 1, 2, 3, 'manual', '2026-01-01')"), {'id': '6'*32, 'member': '1'*32})
        conn.execute(text("insert into nutrition_meals (id, member_id, name, position) values (:id, :member, 'Old meal', 0)"), {'id': '7'*32, 'member': '1'*32})
        before = {name: conn.execute(text(f'select {FOOD_COLUMNS if name == "nutrition_foods" else star(conn, name)} from {name}')).all() for name in ('members', 'nutrition_foods', 'nutrition_meals')}
    command.upgrade(config, 'head')
    inspector = inspect(engine)
    columns = {col['name']: col for col in inspector.get_columns('nutrition_entries')}
    assert set(columns) == set(NutritionEntry.__table__.columns.keys())
    assert {key: value['nullable'] for key, value in columns.items()} == {col.name: col.nullable for col in NutritionEntry.__table__.columns}
    assert {tuple(i['column_names']) for i in inspector.get_indexes('nutrition_entries')} == {('member_id', 'date'), ('meal_id',), ('recipe_id',)}
    assert {fk['referred_table'] for fk in inspector.get_foreign_keys('nutrition_entries')} == {'members', 'nutrition_meals', 'nutrition_foods', 'nutrition_recipes'}
    with engine.connect() as conn:
        for name, rows in before.items(): assert conn.execute(text(f'select {FOOD_COLUMNS if name == "nutrition_foods" else star(conn, name)} from {name}')).all() == rows
        assert conn.execute(text('select count(*) from nutrition_entries')).scalar_one() == 0
    engine.dispose()


def test_entries_migration_downgrade_and_upgrade(tmp_path, monkeypatch):
    config, engine, _ = nutrition_database(tmp_path, monkeypatch)
    command.upgrade(config, '0005_nutrition')
    with engine.begin() as conn:
        conn.execute(text("insert into nutrition_foods (id, member_id, name, basis, kcal, protein, carbs, fat, source, created_at) values (:id, :member, 'Old food', 'g', 100, 1, 2, 3, 'manual', '2026-01-01')"), {'id': '6'*32, 'member': '1'*32})
        conn.execute(text("insert into nutrition_meals (id, member_id, name, position) values (:id, :member, 'Old meal', 0)"), {'id': '7'*32, 'member': '1'*32})
        before = {name: conn.execute(text(f'select {FOOD_COLUMNS if name == "nutrition_foods" else star(conn, name)} from {name}')).all() for name in ('members', 'nutrition_foods', 'nutrition_meals')}
    command.upgrade(config, 'head')
    command.downgrade(config, '0005_nutrition')
    tables = set(inspect(engine).get_table_names())
    assert 'nutrition_entries' not in tables and {'nutrition_foods', 'nutrition_meals'} <= tables
    with engine.connect() as conn:
        for name, rows in before.items(): assert conn.execute(text(f'select {FOOD_COLUMNS if name == "nutrition_foods" else star(conn, name)} from {name}')).all() == rows
    command.upgrade(config, 'head')
    assert 'nutrition_entries' in inspect(engine).get_table_names()
    with engine.connect() as conn:
        for name, rows in before.items(): assert conn.execute(text(f'select {FOOD_COLUMNS if name == "nutrition_foods" else star(conn, name)} from {name}')).all() == rows
    engine.dispose()


AI_TABLES = {'ai_conversations', 'ai_messages', 'ai_actions', 'ai_expiry_audit'}
MEMBER = '1' * 32


def ai_database(tmp_path, monkeypatch):
    config, engine, _ = nutrition_database(tmp_path, monkeypatch)
    command.upgrade(config, '0006_nutrition_entries')
    with engine.begin() as conn:
        conn.execute(text("insert into nutrition_foods (id, member_id, name, basis, kcal, protein, carbs, fat, source, created_at) values (:id, :member, 'Avena', 'g', 389, 16.9, 66.3, 6.9, 'manual', '2026-01-01')"), {'id': '6' * 32, 'member': MEMBER})
        conn.execute(text("insert into nutrition_meals (id, member_id, name, position) values (:id, :member, 'Desayuno', 0)"), {'id': '7' * 32, 'member': MEMBER})
        conn.execute(text("insert into nutrition_entries (id, member_id, meal_id, food_id, date, source, name, unit, quantity, kcal, protein, carbs, fat, created_at) values (:id, :member, :meal, :food, '2026-01-01', 'manual', 'Avena', 'g', 150, 583.5, 25.35, 99.45, 10.35, '2026-01-01')"), {'id': '8' * 32, 'member': MEMBER, 'meal': '7' * 32, 'food': '6' * 32})
        before = {name: [tuple(row) for row in conn.execute(text(f'select {columns(conn, name)} from {name}'))]
                  for name in ('members', 'sessions', 'workout_sessions', 'nutrition_foods', 'nutrition_meals', 'nutrition_entries')}
    return config, engine, before


def assert_seed_data(conn, before, recipe_column=True):
    for name, rows in before.items():
        actual = [tuple(row) for row in conn.execute(text(f'select {columns(conn, name)} from {name}'))]
        if name == 'nutrition_entries' and recipe_column:
            assert all(row[-1] is None for row in actual)
            actual = [row[:-1] for row in actual]
        assert actual == rows


def test_recipe_entry_migration_preserves_existing_entries(tmp_path, monkeypatch):
    config, engine, before = ai_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    assert 'recipe_id' in {column['name'] for column in inspect(engine).get_columns('nutrition_entries')}
    assert ('recipe_id',) in {tuple(index['column_names']) for index in inspect(engine).get_indexes('nutrition_entries')}
    with engine.connect() as conn:
        assert_seed_data(conn, before)
    command.downgrade(config, '0008_recipes')
    assert 'recipe_id' not in {column['name'] for column in inspect(engine).get_columns('nutrition_entries')}
    with engine.connect() as conn:
        assert_seed_data(conn, before, recipe_column=False)
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert_seed_data(conn, before)
    engine.dispose()


def test_target_migration_preserves_existing_data(tmp_path, monkeypatch):
    config, engine, _ = nutrition_database(tmp_path, monkeypatch)
    command.upgrade(config, '0009_entry_recipe')
    with engine.begin() as conn:
        conn.execute(text("insert into nutrition_foods (id, member_id, name, basis, kcal, protein, carbs, fat, source, created_at) values (:id, :member, 'Avena', 'g', 100, 1, 2, 3, 'manual', '2026-01-01')"), {'id': '6'*32, 'member': '1'*32})
        conn.execute(text("insert into nutrition_meals (id, member_id, name, position) values (:id, :member, 'Desayuno', 0)"), {'id': '7'*32, 'member': '1'*32})
        conn.execute(text("insert into nutrition_recipes (id, member_id, name, servings, created_at) values (:id, :member, 'Receta', 2, '2026-01-01')"), {'id': '9'*32, 'member': '1'*32})
        conn.execute(text("insert into nutrition_entries (id, member_id, meal_id, recipe_id, date, source, name, kcal, protein, carbs, fat, created_at) values (:id, :member, :meal, :recipe, '2026-01-01', 'manual_recipe', 'Receta', 100, 1, 2, 3, '2026-01-01')"), {'id': '8'*32, 'member': '1'*32, 'meal': '7'*32, 'recipe': '9'*32})
        before = {name: [tuple(row) for row in conn.execute(text(f'select {columns(conn, name)} from {name}'))]
                  for name in ('members', 'nutrition_foods', 'nutrition_meals', 'nutrition_recipes', 'nutrition_entries')}
    command.upgrade(config, 'head')
    assert 'nutrition_targets' in inspect(engine).get_table_names()
    with engine.connect() as conn:
        assert conn.execute(text('select count(*) from nutrition_targets')).scalar_one() == 0
        for name, rows in before.items():
            assert [tuple(row) for row in conn.execute(text(f'select {columns(conn, name)} from {name}'))] == rows
    command.downgrade(config, '0009_entry_recipe')
    assert 'nutrition_targets' not in inspect(engine).get_table_names()
    with engine.connect() as conn:
        for name, rows in before.items():
            assert [tuple(row) for row in conn.execute(text(f'select {columns(conn, name)} from {name}'))] == rows
    command.upgrade(config, 'head')
    assert 'nutrition_targets' in inspect(engine).get_table_names()
    engine.dispose()


def foreign_keys(engine):
    fresh = create_engine(str(engine.url))
    @event.listens_for(fresh, 'connect')
    def enable(dbapi_connection, _record):
        dbapi_connection.execute('PRAGMA foreign_keys=ON')
    return fresh


def seed_ai(conn, member=MEMBER, conversation='a' * 32):
    conn.execute(text("insert into ai_conversations (id, member_id, title, last_message_at, created_at) values (:id, :member, 'Titulo', '2026-01-01', '2026-01-01')"), {'id': conversation, 'member': member})
    for position, identity in enumerate(('b' * 32, 'c' * 32)):
        conn.execute(text("insert into ai_messages (id, conversation_id, position, role, text, facts, sources, created_at) values (:id, :conversation, :position, 'user', 'Hola', '[]', '[]', '2026-01-01')"), {'id': identity, 'conversation': conversation, 'position': position})
        conn.execute(text("insert into ai_actions (id, conversation_id, message_id, type, status, payload, created_at) values (:id, :conversation, :message, 'log_meal', :status, '{}', '2026-01-01')"), {'id': str(position + 1) * 32, 'conversation': conversation, 'message': identity, 'status': ('pending', 'discarded')[position]})


def test_ai_migration_preserves_existing_member_data(tmp_path, monkeypatch):
    config, engine, before = ai_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    inspector = inspect(engine)
    assert AI_TABLES <= set(inspector.get_table_names())
    assert ('member_id', 'last_message_at') in {tuple(i['column_names']) for i in inspector.get_indexes('ai_conversations')}
    assert {tuple(i['column_names']) for i in inspector.get_indexes('ai_messages') if i['unique']} == {('conversation_id', 'position')}
    assert {tuple(i['column_names']) for i in inspector.get_indexes('ai_actions') if i['unique']} == {('message_id',)}
    assert {fk['referred_table'] for fk in inspector.get_foreign_keys('ai_actions')} == {'ai_conversations', 'ai_messages'}
    assert not inspector.get_foreign_keys('ai_expiry_audit')
    assert {'nutrition_recipes', 'nutrition_recipe_ingredients'} <= set(inspector.get_table_names())
    assert {fk['referred_table'] for fk in inspector.get_foreign_keys('nutrition_recipe_ingredients')} == {'nutrition_recipes', 'nutrition_foods'}
    assert {column['name'] for column in inspector.get_columns('nutrition_recipes')} == {'id', 'member_id', 'name', 'servings', 'created_at'}
    assert {column['name'] for column in inspector.get_columns('nutrition_recipe_ingredients')} == {'id', 'recipe_id', 'food_id', 'position', 'quantity', 'unit'}
    with engine.connect() as conn:
        assert any(row[1] == 'uq_nutrition_recipes_member_name_ci' and row[2]
                   for row in conn.execute(text('pragma index_list(nutrition_recipes)')))
    with engine.connect() as conn:
        assert_seed_data(conn, before)
        for name in AI_TABLES:
            assert conn.execute(text(f'select count(*) from {name}')).scalar_one() == 0
        for name in ('nutrition_recipes', 'nutrition_recipe_ingredients'):
            assert conn.execute(text(f'select count(*) from {name}')).scalar_one() == 0
    engine.dispose()


def test_ai_member_delete_cascades_conversations_without_audit_fk(tmp_path, monkeypatch):
    config, engine, _ = ai_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    command.downgrade(config, '0006_nutrition_entries')
    command.upgrade(config, 'head')
    engine.dispose()
    fresh = foreign_keys(create_engine(str(engine.url)))
    other = '9' * 32
    with fresh.begin() as conn:
        conn.execute(text("insert into members (id, email, password_hash, created_at) values (:id, 'ai@example.com', 'hash', '2026-01-01')"), {'id': other})
        seed_ai(conn, member=other, conversation='d' * 32)
        conn.execute(text("insert into ai_expiry_audit (id, conversation_id, expired_at, code) values (:id, :conversation, '2026-01-01', 'expired')"), {'id': 'e' * 32, 'conversation': 'd' * 32})
        conn.execute(text('delete from members where id = :id'), {'id': other})
    with fresh.connect() as conn:
        for table in ('ai_conversations', 'ai_messages', 'ai_actions'):
            assert conn.execute(text(f'select count(*) from {table}')).scalar_one() == 0
        assert conn.execute(text('select conversation_id, code from ai_expiry_audit')).one() == ('d' * 32, 'expired')
        assert conn.execute(text('select count(*) from members')).scalar_one() == 1
    fresh.dispose()


def test_ai_migration_downgrade_and_upgrade(tmp_path, monkeypatch):
    config, engine, before = ai_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    command.downgrade(config, '0007_ai_conversations')
    assert not {'nutrition_recipes', 'nutrition_recipe_ingredients'} & set(inspect(engine).get_table_names())
    with engine.connect() as conn:
        assert_seed_data(conn, before, recipe_column=False)
    command.upgrade(config, 'head')
    assert {'nutrition_recipes', 'nutrition_recipe_ingredients'} <= set(inspect(engine).get_table_names())
    command.downgrade(config, '0006_nutrition_entries')
    assert not AI_TABLES & set(inspect(engine).get_table_names())
    with engine.connect() as conn:
        assert_seed_data(conn, before, recipe_column=False)
    command.upgrade(config, 'head')
    assert AI_TABLES <= set(inspect(engine).get_table_names())
    with engine.connect() as conn:
        assert_seed_data(conn, before)
    engine.dispose()


def test_deleting_a_conversation_cascades_messages_and_actions(tmp_path, monkeypatch):
    config, engine, _ = ai_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    fresh = foreign_keys(engine)
    with fresh.begin() as conn:
        seed_ai(conn)
        conn.execute(text('delete from ai_conversations where id = :id'), {'id': 'a' * 32})
    with fresh.connect() as conn:
        assert conn.execute(text('select count(*) from ai_messages')).scalar_one() == 0
        assert conn.execute(text('select count(*) from ai_actions')).scalar_one() == 0
        assert conn.execute(text('select count(*) from nutrition_entries')).scalar_one() == 1
    fresh.dispose()


def test_routine_lifecycle_migration_keeps_existing_routines(tmp_path, monkeypatch):
    config, engine, _ = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, '0010_targets')
    with engine.begin() as conn:
        exercise = conn.execute(text('select id from exercises limit 1')).scalar_one()
        conn.execute(text("insert into routines (id, member_id, name, notes, created_at) values (:id, :member, 'Old routine', 'Routine note', '2026-01-01')"), {'id': '3'*32, 'member': '1'*32})
        conn.execute(text("insert into routine_exercises (id, routine_id, position, exercise_id, target_sets, target_reps, notes) values (:id, :routine, 0, :exercise, 3, 8, 'Old note')"), {'id': '2'*32, 'routine': '3'*32, 'exercise': exercise})
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at, finished_at, deleted_at) values (:id, :member, :routine, 'Old routine', '2026-01-01', '2026-01-02', null)"), {'id': '4'*32, 'member': '1'*32, 'routine': '3'*32})
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at, draft_of) values (:id, :member, :routine, 'Old routine', '2026-01-03', :member)"), {'id': '5'*32, 'member': '1'*32, 'routine': '3'*32})
    tables = ('routines', 'routine_exercises', 'workout_sessions')

    def rows(conn, columns=None):
        return {table: [{k: v for k, v in row.items() if columns is None or k in columns.get(table, row)}
                        for row in conn.execute(text(f'select {star(conn, table)} from {table} order by id')).mappings()] for table in tables}
    with engine.connect() as conn:
        before = rows(conn)
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        after = rows(conn)
        assert conn.execute(text('select archived_at, deleted_at from routines')).one() == (None, None)
    for table, expected in before.items():
        assert [{k: row[k] for k in expected[0]} for row in after[table]] == expected
    command.downgrade(config, '0010_targets')
    assert not {'archived_at', 'deleted_at'} & {c['name'] for c in inspect(engine).get_columns('routines')}
    with engine.connect() as conn:
        assert rows(conn) == before
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert conn.execute(text('select archived_at, deleted_at from routines')).one() == (None, None)
        assert conn.execute(text('select count(*) from workout_sessions where routine_id = :r'), {'r': '3'*32}).scalar_one() == 2
    engine.dispose()


def test_body_measurements_migration_keeps_existing_data(tmp_path, monkeypatch):
    from alembic.script import ScriptDirectory
    config, engine, before = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, '0011_routine_lifecycle')
    with engine.begin() as conn:
        conn.execute(text("insert into routines (id, member_id, name, notes, created_at) values (:id, :member, 'Old routine', null, '2026-01-01')"), {'id': '3'*32, 'member': '1'*32})
    tables = ('members', 'sessions', 'routines')
    with engine.connect() as conn:
        existing = {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables}
    assert 'body_measurements' not in inspect(engine).get_table_names()
    command.upgrade(config, 'head')
    heads = ScriptDirectory.from_config(config).get_heads()
    assert heads == ['0023_professional_collaboration']
    assert ScriptDirectory.from_config(config).get_revision('0018_food_brand_barcode').down_revision == '0017_off_product_cache'
    assert 'body_measurements' in inspect(engine).get_table_names()
    indexes = {i['name']: i for i in inspect(engine).get_indexes('body_measurements')}
    assert indexes['uq_body_measurements_member_date']['unique']
    with engine.connect() as conn:
        assert conn.execute(text('select count(*) from body_measurements')).scalar_one() == 0
        assert {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables} == existing
    command.downgrade(config, '0011_routine_lifecycle')
    assert 'body_measurements' not in inspect(engine).get_table_names()
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables} == existing
    engine.dispose()


def test_weekly_session_target_migration_keeps_existing_data(tmp_path, monkeypatch):
    from alembic.script import ScriptDirectory
    config, engine, before = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, '0012_body_measurements')
    with engine.begin() as conn:
        conn.execute(text("insert into routines (id, member_id, name, notes, created_at) values (:id, :member, 'Old routine', null, '2026-01-01')"), {'id': '3'*32, 'member': '1'*32})
    tables = ('members', 'sessions', 'routines')
    with engine.connect() as conn:
        existing = {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables}
    assert 'weekly_session_targets' not in inspect(engine).get_table_names()
    command.upgrade(config, 'head')
    assert ScriptDirectory.from_config(config).get_heads() == ['0023_professional_collaboration']
    engine.dispose()
    indexes = {i['name']: i for i in inspect(engine).get_indexes('weekly_session_targets')}
    assert indexes['uq_weekly_session_targets_member_week']['unique']
    with engine.connect() as conn:
        assert conn.execute(text('select count(*) from weekly_session_targets')).scalar_one() == 0
        assert {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables} == existing
    command.downgrade(config, '0012_body_measurements')
    assert 'weekly_session_targets' not in inspect(engine).get_table_names()
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables} == existing
    engine.dispose()


def test_community_profile_migration_keeps_existing_data(tmp_path, monkeypatch):
    from alembic.script import ScriptDirectory
    config, engine, before = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, '0013_weekly_session_target')
    with engine.begin() as conn:
        conn.execute(text("insert into routines (id, member_id, name, notes, created_at) values (:id, :member, 'Old routine', null, '2026-01-01')"), {'id': '3'*32, 'member': '1'*32})
    tables = ('members', 'sessions', 'routines')
    with engine.connect() as conn:
        existing = {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables}
    names = {'community_profiles', 'community_audit_events'}
    assert not names & set(inspect(engine).get_table_names())
    command.upgrade(config, 'head')
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ['0023_professional_collaboration']
    assert script.get_revision('0014_community_profile').down_revision == '0013_weekly_session_target'
    engine.dispose()
    assert names <= set(inspect(engine).get_table_names())
    indexes = {i['name']: i for i in inspect(engine).get_indexes('community_profiles')}
    assert indexes['uq_community_profiles_handle']['unique'] and indexes['uq_community_profiles_member']['unique']
    with engine.connect() as conn:
        for table in names:
            assert conn.execute(text(f'select count(*) from {table}')).scalar_one() == 0
        assert {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables} == existing
    command.downgrade(config, '0013_weekly_session_target')
    assert not names & set(inspect(engine).get_table_names())
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables} == existing
    engine.dispose()


def test_friend_requests_migration_keeps_existing_data(tmp_path, monkeypatch):
    from alembic.script import ScriptDirectory
    config, engine, before = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, '0015_custom_exercises')
    with engine.begin() as conn:
        conn.execute(text("insert into routines (id, member_id, name, notes, created_at) values (:id, :member, 'Old routine', null, '2026-01-01')"), {'id': '3'*32, 'member': '1'*32})
        conn.execute(text("insert into community_profiles (id, member_id, pseudonym, handle, created_at, updated_at) values (:id, :member, :ps, 'ana', '2026-01-01', '2026-01-01')"), {'id': '4'*32, 'member': '1'*32, 'ps': 'p'*32})
    tables = ('members', 'sessions', 'routines', 'community_profiles')
    with engine.connect() as conn:
        existing = {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables}
    names = {'friend_requests', 'friendships'}
    assert not names & set(inspect(engine).get_table_names())
    command.upgrade(config, 'head')
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ['0023_professional_collaboration']
    assert script.get_revision('0016_friend_requests').down_revision == '0015_custom_exercises'
    engine.dispose()
    assert names <= set(inspect(engine).get_table_names())
    indexes = {i['name']: i for i in inspect(engine).get_indexes('friend_requests')}
    assert indexes['uq_friend_requests_pending']['unique']
    assert {i['name']: i['unique'] for i in inspect(engine).get_indexes('friendships')}['uq_friendships_pair']
    with engine.connect() as conn:
        for table in names:
            assert conn.execute(text(f'select count(*) from {table}')).scalar_one() == 0
        assert {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables} == existing
    command.downgrade(config, '0015_custom_exercises')
    assert not names & set(inspect(engine).get_table_names())
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables} == existing
    engine.dispose()


def test_blocks_and_notifications_migration_keeps_existing_data(tmp_path, monkeypatch):
    from alembic.script import ScriptDirectory
    from sqlalchemy.exc import IntegrityError
    config, engine, before = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, '0018_food_brand_barcode')
    with engine.begin() as conn:
        conn.execute(text("insert into members (id, email, password_hash, display_name, created_at) values (:id, 'b@example.com', 'hash', 'B', '2026-01-01')"), {'id': '7' * 32})
        conn.execute(text("insert into community_profiles (id, member_id, pseudonym, handle, created_at, updated_at) values (:id, :member, :ps, :handle, '2026-01-01', '2026-01-01')"), {'id': '4' * 32, 'member': '1' * 32, 'ps': 'p' * 32, 'handle': 'ana'})
        conn.execute(text("insert into friend_requests (id, sender_id, recipient_id, status, created_at) values (:id, :a, :b, 'pending', '2026-01-01')"), {'id': '5' * 32, 'a': '1' * 32, 'b': '7' * 32})
        conn.execute(text("insert into friendships (id, member_low_id, member_high_id, since) values (:id, :a, :b, '2026-01-01')"), {'id': '6' * 32, 'a': '1' * 32, 'b': '7' * 32})
    tables = ('members', 'sessions', 'community_profiles', 'friend_requests', 'friendships')
    with engine.connect() as conn:
        existing = {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables}
    names = {'community_blocks', 'notifications'}
    assert not names & set(inspect(engine).get_table_names())
    command.upgrade(config, 'head')
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ['0023_professional_collaboration']
    assert script.get_revision('0019_blocks_notifications').down_revision == '0018_food_brand_barcode'
    engine.dispose()
    assert names <= set(inspect(engine).get_table_names())
    assert {i['name']: i['unique'] for i in inspect(engine).get_indexes('community_blocks')}['uq_community_blocks_pair']
    with engine.connect() as conn:
        for table in names:
            assert conn.execute(text(f'select count(*) from {table}')).scalar_one() == 0
        assert {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables} == existing
    block = "insert into community_blocks (id, blocker_id, blocked_id, created_at) values (:id, :a, :b, '2026-01-02')"
    with engine.begin() as conn:
        conn.execute(text(block), {'id': '8' * 32, 'a': '1' * 32, 'b': '7' * 32})
        conn.execute(text("insert into notifications (id, member_id, actor_id, type, group_name, created_at) values (:id, :a, :b, 'friend_request_received', 'social', '2026-01-02')"), {'id': '9' * 32, 'a': '7' * 32, 'b': '1' * 32})
        assert conn.execute(text('select is_read from notifications')).scalar_one() in (0, False)
    try:
        with engine.begin() as conn:
            conn.execute(text(block), {'id': 'a' * 32, 'a': '1' * 32, 'b': '7' * 32})
    except IntegrityError:
        pass
    else:
        raise AssertionError('a second block of the same pair must fail')
    command.downgrade(config, '0018_food_brand_barcode')
    assert not names & set(inspect(engine).get_table_names())
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables} == existing
    engine.dispose()


def test_reports_migration_keeps_existing_data(tmp_path, monkeypatch):
    from alembic.script import ScriptDirectory
    config, engine, before = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, '0019_blocks_notifications')
    with engine.begin() as conn:
        conn.execute(text("insert into members (id, email, password_hash, display_name, created_at) values (:id, 'b@example.com', 'hash', 'B', '2026-01-01')"), {'id': '7' * 32})
        conn.execute(text("insert into community_profiles (id, member_id, pseudonym, handle, created_at, updated_at) values (:id, :member, :ps, :handle, '2026-01-01', '2026-01-01')"), {'id': '4' * 32, 'member': '1' * 32, 'ps': 'p' * 32, 'handle': 'ana'})
        conn.execute(text("insert into community_blocks (id, blocker_id, blocked_id, created_at) values (:id, :a, :b, '2026-01-02')"), {'id': '8' * 32, 'a': '1' * 32, 'b': '7' * 32})
        conn.execute(text("insert into community_audit_events (id, event, at, actor) values (:id, 'visibility_changed', '2026-01-02', :ps)"), {'id': '9' * 32, 'ps': 'p' * 32})
    tables = ('members', 'sessions', 'community_profiles', 'community_blocks', 'community_audit_events')
    with engine.connect() as conn:
        existing = {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables}
    assert 'community_reports' not in inspect(engine).get_table_names()
    command.upgrade(config, 'head')
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ['0023_professional_collaboration']
    assert script.get_revision('0020_reports').down_revision == '0019_blocks_notifications'
    engine.dispose()
    assert 'community_reports' in inspect(engine).get_table_names()
    with engine.connect() as conn:
        assert conn.execute(text('select count(*) from community_reports')).scalar_one() == 0
        for table in tables[:-1]:
            assert conn.execute(text(f'select {star(conn, table)} from {table} order by id')).all() == existing[table]
        old = conn.execute(text('select * from community_audit_events')).all()
        assert [row[:4] for row in old] == [row for row in existing['community_audit_events']] and old[0].target is None
    with engine.begin() as conn:
        conn.execute(text("insert into community_reports (id, reporter_id, reported_id, reported_handle, reason, created_at) values (:id, :a, :b, 'bea', 'spam', '2026-01-03')"), {'id': 'a' * 32, 'a': '1' * 32, 'b': '7' * 32})
        assert conn.execute(text('select state, operator_emailed from community_reports')).one() in (('open', 0), ('open', False))
    command.downgrade(config, '0019_blocks_notifications')
    assert 'community_reports' not in inspect(engine).get_table_names()
    assert 'target' not in {c['name'] for c in inspect(engine).get_columns('community_audit_events')}
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables[:-1]} == {t: existing[t] for t in tables[:-1]}
    engine.dispose()


def test_the_off_product_cache_migration_keeps_existing_data(tmp_path, monkeypatch):
    from alembic.script import ScriptDirectory
    config, engine, before = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, '0016_friend_requests')
    with engine.begin() as conn:
        conn.execute(text("insert into routines (id, member_id, name, notes, created_at) values (:id, :member, 'Old routine', null, '2026-01-01')"), {'id': '3'*32, 'member': '1'*32})
    tables = ('members', 'sessions', 'routines')
    with engine.connect() as conn:
        existing = {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables}
    assert 'off_product_cache' not in inspect(engine).get_table_names()
    command.upgrade(config, 'head')
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ['0023_professional_collaboration']
    assert script.get_revision('0017_off_product_cache').down_revision == '0016_friend_requests'
    engine.dispose()
    assert 'off_product_cache' in inspect(engine).get_table_names()
    with engine.begin() as conn:
        conn.execute(text("insert into off_product_cache (code, product, fetched_at) values ('8410000001013', '{}', '2026-01-01')"))
    with engine.connect() as conn:
        assert {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables} == existing
    command.downgrade(config, '0016_friend_requests')
    assert 'off_product_cache' not in inspect(engine).get_table_names()
    with engine.connect() as conn:
        assert {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables} == existing
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables} == existing
        assert conn.execute(text('select count(*) from off_product_cache')).scalar_one() == 0
    engine.dispose()


def test_the_food_brand_barcode_migration_keeps_existing_data(tmp_path, monkeypatch):
    from alembic.script import ScriptDirectory
    from sqlalchemy.exc import IntegrityError
    config, engine, before = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, '0017_off_product_cache')
    food = ("insert into nutrition_foods (id, member_id, name, basis, kcal, protein, carbs, fat, source, created_at"
            "{extra}) values (:id, :member, :name, 'g', 100, 1, 2, 3, :source, '2026-01-01'{values})")
    with engine.begin() as conn:
        conn.execute(text(food.format(extra='', values='')), {'id': '4' * 32, 'member': '1' * 32, 'name': 'Pan', 'source': 'manual'})
    tables = ('members', 'sessions', 'nutrition_foods')
    with engine.connect() as conn:
        existing = {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in tables}
    assert 'barcode' not in {c['name'] for c in inspect(engine).get_columns('nutrition_foods')}
    command.upgrade(config, 'head')
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ['0023_professional_collaboration']
    assert script.get_revision('0018_food_brand_barcode').down_revision == '0017_off_product_cache'
    engine.dispose()
    with engine.connect() as conn:
        assert conn.execute(text('select name, source, brand, barcode from nutrition_foods')).all() == [('Pan', 'manual', None, None)]
        for table in ('members', 'sessions'):
            assert conn.execute(text(f'select {star(conn, table)} from {table} order by id')).all() == existing[table]
    extra = ', brand, barcode'
    values = ", 'Marca', '8410000001013'"
    with engine.begin() as conn:
        conn.execute(text(food.format(extra=extra, values=values)), {'id': '5' * 32, 'member': '1' * 32, 'name': 'Avena', 'source': 'off'})
    for failing in ({'id': '6' * 32, 'member': '1' * 32},):
        try:
            with engine.begin() as conn:
                conn.execute(text(food.format(extra=extra, values=values)), {**failing, 'name': 'Avena 2', 'source': 'off'})
        except IntegrityError:
            pass
        else:
            raise AssertionError('a second copy of the same code for one member must fail')
    with engine.begin() as conn:
        conn.execute(text("insert into members (id, email, password_hash, display_name, created_at) values (:id, 'b@example.com', 'hash', 'B', '2026-01-01')"), {'id': '7' * 32})
        conn.execute(text(food.format(extra=extra, values=values)), {'id': '8' * 32, 'member': '7' * 32, 'name': 'Avena', 'source': 'off'})
        conn.execute(text(food.format(extra='', values='')), {'id': '9' * 32, 'member': '1' * 32, 'name': 'Otro pan', 'source': 'manual'})
    command.downgrade(config, '0017_off_product_cache')
    columns = {c['name'] for c in inspect(engine).get_columns('nutrition_foods')}
    assert not {'brand', 'barcode'} & columns
    with engine.connect() as conn:
        assert conn.execute(text("select name, source from nutrition_foods where source = 'off' order by id")).all() == [('Avena', 'off'), ('Avena', 'off')]
        assert conn.execute(text("select count(*) from nutrition_foods")).scalar_one() == 4
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert conn.execute(text("select name, source, brand, barcode from nutrition_foods where source = 'off'")).all() == [
            ('Avena', 'off', None, None), ('Avena', 'off', None, None)]
    engine.dispose()


GOAL_TABLES = ('members', 'sessions', 'routines', 'body_measurements')
GOAL_INSERT = ("insert into body_goals (id, member_id, weight_kg, start_kg, set_on, created_at, updated_at) "
               "values (:id, :member, 77.0, 81.9, '2026-09-14', '2026-09-20', '2026-09-20')")


def goal_database(tmp_path, monkeypatch):
    """A database at 0021_cardio with a member, a session, a routine and two measurements."""
    config, engine, _ = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, '0021_cardio')
    with engine.begin() as conn:
        conn.execute(text("insert into routines (id, member_id, name, notes, created_at) values (:id, :member, 'Old routine', null, '2026-01-01')"), {'id': '3'*32, 'member': '1'*32})
        for n, (day, weight) in enumerate((('2026-09-10', 82.4), ('2026-09-14', 81.9))):
            conn.execute(text("insert into body_measurements (id, member_id, date, weight_kg, waist_cm, note, created_at, updated_at) values (:id, :member, :day, :weight, null, 'old', '2026-09-14', '2026-09-14')"),
                         {'id': f'{n + 4}' * 32, 'member': '1'*32, 'day': day, 'weight': weight})
    return config, engine


def goal_rows(engine):
    with engine.connect() as conn:
        return {t: conn.execute(text(f'select {star(conn, t)} from {t} order by id')).all() for t in GOAL_TABLES}


def test_body_goal_migration_keeps_existing_data(tmp_path, monkeypatch):
    from alembic.script import ScriptDirectory
    from sqlalchemy.exc import IntegrityError
    config, engine = goal_database(tmp_path, monkeypatch)
    existing = goal_rows(engine)
    assert len(existing['body_measurements']) == 2
    assert 'body_goals' not in inspect(engine).get_table_names()
    command.upgrade(config, 'head')
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ['0023_professional_collaboration']
    assert script.get_revision('0022_body_goal').down_revision == '0021_cardio'
    schema = inspect(engine)
    assert {c['name'] for c in schema.get_columns('body_goals')} == {
        'id', 'member_id', 'weight_kg', 'start_kg', 'set_on', 'created_at', 'updated_at'}
    assert not any(c['nullable'] for c in schema.get_columns('body_goals') if c['name'] != 'id')
    indexes = {i['name']: i for i in schema.get_indexes('body_goals')}
    assert indexes['uq_body_goals_member_id']['unique'] and indexes['uq_body_goals_member_id']['column_names'] == ['member_id']
    with engine.connect() as conn:
        assert conn.execute(text('select count(*) from body_goals')).scalar_one() == 0
    assert goal_rows(engine) == existing
    with engine.begin() as conn:
        conn.execute(text(GOAL_INSERT), {'id': 'a'*32, 'member': '1'*32})
    try:
        with engine.begin() as conn:
            conn.execute(text(GOAL_INSERT), {'id': 'b'*32, 'member': '1'*32})
    except IntegrityError:
        pass
    else:
        raise AssertionError('a second goal for the same member must fail')
    with engine.connect() as conn:
        assert conn.execute(text('select weight_kg, start_kg, set_on from body_goals')).one() == (77.0, 81.9, '2026-09-14')
    assert goal_rows(engine) == existing
    engine.dispose()


def test_body_goal_migration_downgrade_and_upgrade(tmp_path, monkeypatch):
    import pytest
    config, engine = goal_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    existing = goal_rows(engine)
    with engine.begin() as conn:
        conn.execute(text(GOAL_INSERT), {'id': 'a'*32, 'member': '1'*32})
    with pytest.raises(RuntimeError) as error:
        command.downgrade(config, '0021_cardio')
    assert '1 weight goal(s)' in str(error.value)
    with engine.connect() as conn:
        assert conn.execute(text('select version_num from alembic_version')).scalar_one() == '0022_body_goal'
        assert conn.execute(text('select count(*) from body_goals')).scalar_one() == 1
    assert goal_rows(engine) == existing
    with engine.begin() as conn:
        conn.execute(text('delete from body_goals'))
    command.downgrade(config, '0021_cardio')
    assert 'body_goals' not in inspect(engine).get_table_names()
    with engine.connect() as conn:
        assert conn.execute(text('select version_num from alembic_version')).scalar_one() == '0021_cardio'
    assert goal_rows(engine) == existing
    command.upgrade(config, 'head')
    assert 'body_goals' in inspect(engine).get_table_names()
    with engine.connect() as conn:
        assert conn.execute(text('select count(*) from body_goals')).scalar_one() == 0
    assert goal_rows(engine) == existing
    engine.dispose()


PRO_TABLES = ('pro_invitations', 'pro_relations', 'pro_grants', 'pro_audit_events')


def test_professional_collaboration_migration_keeps_existing_data(tmp_path, monkeypatch):
    import pytest
    from alembic.script import ScriptDirectory
    from sqlalchemy.exc import IntegrityError
    config, engine = goal_database(tmp_path, monkeypatch)
    command.upgrade(config, '0022_body_goal')
    existing = goal_rows(engine)
    assert existing['members'] and existing['sessions'] and len(existing['body_measurements']) == 2
    assert not {'account_type', 'specialty'} & {c['name'] for c in inspect(engine).get_columns('members')}
    assert not set(PRO_TABLES) & set(inspect(engine).get_table_names())
    command.upgrade(config, 'head')
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ['0023_professional_collaboration']
    assert script.get_revision('0023_professional_collaboration').down_revision == '0022_body_goal'
    schema = inspect(engine)
    columns = {c['name']: c for c in schema.get_columns('members')}
    assert columns['account_type']['nullable'] is False and columns['specialty']['nullable'] is True
    with engine.connect() as conn:
        assert conn.execute(text('select account_type, specialty from members')).all() == [('member', None)] * len(existing['members'])
        for table in PRO_TABLES:
            assert conn.execute(text(f'select count(*) from {table}')).scalar_one() == 0, table
        assert conn.execute(text('select count(*) from body_measurements')).scalar_one() == 2
    assert set(PRO_TABLES) <= set(inspect(engine).get_table_names())
    indexes = {i['name'] for t in PRO_TABLES for i in schema.get_indexes(t) if i['unique']}
    assert {'uq_pro_invitations_pending', 'uq_pro_relations_active', 'uq_pro_grants_relation_scope'} <= indexes
    invitation = ("insert into pro_invitations (id, member_id, email, scopes, status, token_hash, created_at, expires_at) "
                  "values (:id, :member, 'c@example.com', '[\"training\"]', :status, :hash, '2026-01-01', '2026-01-08')")
    member = existing['members'][0][0]
    with engine.begin() as conn:
        conn.execute(text(invitation), {'id': 'a'*32, 'member': member, 'status': 'pending', 'hash': 'h1'})
        conn.execute(text(invitation), {'id': 'b'*32, 'member': member, 'status': 'revoked', 'hash': 'h2'})
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(text(invitation), {'id': 'c'*32, 'member': member, 'status': 'pending', 'hash': 'h3'})
    with pytest.raises(RuntimeError) as error:
        command.downgrade(config, '0022_body_goal')
    assert '2 collaboration row(s)' in str(error.value)
    with engine.begin() as conn:
        conn.execute(text('delete from pro_invitations'))
    command.downgrade(config, '0022_body_goal')
    assert not {'account_type', 'specialty'} & {c['name'] for c in inspect(engine).get_columns('members')}
    assert not set(PRO_TABLES) & set(inspect(engine).get_table_names())
    assert goal_rows(engine) == existing
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert conn.execute(text('select count(*) from pro_invitations')).scalar_one() == 0
    engine.dispose()
