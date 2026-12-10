import os
import subprocess
import sys
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session as DBSession, sessionmaker

from app import seed_demo
from app.config import settings
from app.models import (
    AiAction, AiConversation, AiMessage, Base, EmailToken, Exercise, Member, NutritionEntry,
    NutritionFood, NutritionMeal, NutritionRecipe, NutritionRecipeIngredient, NutritionTarget,
    Routine, RoutineExercise, Session, WorkoutSession, WorkoutSessionExercise, WorkoutSessionSet,
)
from app.security.passwords import hash_password

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def run_seed(engine, *argv):
    return seed_demo.main(list(argv), session_factory=sessionmaker(bind=engine, expire_on_commit=False))


def dump(engine):
    with engine.connect() as conn:
        return {t.name: sorted(map(repr, conn.execute(select(t)).fetchall())) for t in Base.metadata.sorted_tables}


def populate(db, email):
    """One row in every table owned by a member; returns (model, id) pairs."""
    exercise = db.scalars(select(Exercise)).first()
    member = Member(email=email, password_hash=hash_password('long password'), email_verified_at=NOW, display_name='X')
    db.add(member); db.flush()
    routine = Routine(member_id=member.id, name='Rutina')
    db.add(routine); db.flush()
    routine_exercise = RoutineExercise(routine_id=routine.id, position=1, exercise_id=exercise.id, target_sets=3, target_reps=8)
    workout = WorkoutSession(member_id=member.id, routine_id=routine.id, routine_name='Rutina', started_at=NOW, finished_at=NOW)
    db.add_all([routine_exercise, workout]); db.flush()
    session_exercise = WorkoutSessionExercise(session_id=workout.id, position=1, exercise_id=exercise.id)
    db.add(session_exercise); db.flush()
    workout_set = WorkoutSessionSet(session_exercise_id=session_exercise.id, position=1, weight_kg=Decimal('50'), reps=8, completed=True)
    food = NutritionFood(member_id=member.id, name='Arroz', basis='g', kcal=1, protein=1, carbs=1, fat=1)
    recipe = NutritionRecipe(member_id=member.id, name='Plato', servings=1)
    meal = NutritionMeal(member_id=member.id, name='Desayuno', position=1)
    target = NutritionTarget(member_id=member.id, kcal=2000, protein=100, carbs=200, fat=60, effective_from=date(2026, 1, 1))
    db.add_all([workout_set, food, recipe, meal, target]); db.flush()
    ingredient = NutritionRecipeIngredient(recipe_id=recipe.id, food_id=food.id, position=1, quantity=100, unit='g')
    entry = NutritionEntry(member_id=member.id, meal_id=meal.id, food_id=food.id, date=date(2026, 1, 1), source='food',
                           name='Arroz', kcal=1, protein=1, carbs=1, fat=1)
    conversation = AiConversation(member_id=member.id, title='Hola')
    db.add_all([ingredient, entry, conversation]); db.flush()
    message = AiMessage(conversation_id=conversation.id, position=1, role='user', text='hola')
    db.add(message); db.flush()
    action = AiAction(conversation_id=conversation.id, message_id=message.id, type='create_routine')
    token = EmailToken(member_id=member.id, purpose='verify', token_hash=uuid.uuid4().hex, expires_at=NOW)
    login = Session(member_id=member.id, token_hash=uuid.uuid4().hex, expires_at=NOW)
    db.add_all([action, token, login]); db.flush()
    rows = [member, routine, routine_exercise, workout, session_exercise, workout_set, food, recipe, meal, target,
            ingredient, entry, conversation, message, action, token, login]
    return member, [(type(r), r.id) for r in rows]


def snapshot(db, refs):
    return {(m.__tablename__, i): repr([getattr(db.get(m, i), c.key) for c in m.__table__.columns]) for m, i in refs}


@pytest.fixture
def allow(monkeypatch):
    monkeypatch.setenv(seed_demo.ALLOW_ENV_VAR, 'true')


def test_the_seed_refuses_to_run_unless_allowed(engine, seeded, monkeypatch, capsys):
    with DBSession(engine) as db:
        populate(db, 'ordinary@example.com'); populate(db, seed_demo.DEMO_EMAIL); db.commit()
    before = dump(engine)
    for value in (None, '', 'false', '1', 'yes', 'TRUE'):
        for argv in ([], ['--reset']):
            if value is None: monkeypatch.delenv(seed_demo.ALLOW_ENV_VAR, raising=False)
            else: monkeypatch.setenv(seed_demo.ALLOW_ENV_VAR, value)
            assert run_seed(engine, *argv) != 0
            assert seed_demo.ALLOW_ENV_VAR in capsys.readouterr().err
            assert dump(engine) == before
    env = {k: v for k, v in os.environ.items() if k != seed_demo.ALLOW_ENV_VAR}
    result = subprocess.run([sys.executable, '-m', 'app.seed_demo'], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode != 0 and seed_demo.ALLOW_ENV_VAR in result.stderr


def test_the_seed_runs_when_explicitly_allowed(tmp_path, monkeypatch, allow):
    url = f'sqlite:///{tmp_path}/db.sqlite'
    monkeypatch.setattr(settings, 'database_url', url)
    command.upgrade(Config(str(ROOT / 'alembic.ini')), 'head')
    engine = create_engine(url)
    assert run_seed(engine) == 0
    with DBSession(engine) as db:
        member = db.scalar(select(Member).where(Member.email == seed_demo.DEMO_EMAIL))
        assert member.email_verified_at is not None and member.display_name
    engine.dispose()


def test_the_demo_member_can_sign_in(engine, client, allow):
    assert run_seed(engine) == 0
    r = client.post('/api/auth/login', json={'email': seed_demo.DEMO_EMAIL, 'password': seed_demo.DEMO_PASSWORD})
    assert r.status_code == 200
    me = client.get('/api/auth/me').json()
    assert me['onboarded'] is True and me['display_name']
    with DBSession(engine) as db:
        stored = db.scalar(select(Member.password_hash).where(Member.email == seed_demo.DEMO_EMAIL))
    assert stored != seed_demo.DEMO_PASSWORD and stored.startswith('$argon2') and len(seed_demo.DEMO_PASSWORD) >= 12


def test_running_the_seed_twice_changes_nothing(engine, seeded, fake_clock, allow):
    with DBSession(engine) as db:
        populate(db, 'ordinary@example.com'); db.commit()
    assert run_seed(engine) == 0
    with DBSession(engine) as db:
        first_id = db.scalar(select(Member.id).where(Member.email == seed_demo.DEMO_EMAIL))
    after_first = dump(engine)
    assert run_seed(engine) == 0
    assert dump(engine) == after_first
    with DBSession(engine) as db:
        assert db.scalar(select(Member.id).where(Member.email == seed_demo.DEMO_EMAIL)) == first_id


def test_reset_removes_only_the_demo_data(engine, seeded, allow):
    with DBSession(engine) as db:
        _, ordinary = populate(db, 'ordinary@example.com')
        demo, demo_refs = populate(db, seed_demo.DEMO_EMAIL)
        other_demo, other_refs = populate(db, 'otro@demo.fitos.local')
        db.commit()
        ordinary_before = snapshot(db, ordinary)
        old_id = demo.id
    with engine.connect() as conn:
        catalog_before = conn.execute(text('select * from exercises order by id')).fetchall()
    assert run_seed(engine, '--reset') == 0
    with DBSession(engine) as db:
        assert all(db.get(m, i) is None for m, i in demo_refs + other_refs)
        new = db.scalar(select(Member).where(Member.email == seed_demo.DEMO_EMAIL))
        assert new and new.id != old_id and new.email_verified_at and new.display_name
        assert db.scalar(select(Member).where(Member.email == 'otro@demo.fitos.local')) is None
        assert snapshot(db, ordinary) == ordinary_before
    with engine.connect() as conn:
        assert conn.execute(text('select * from exercises order by id')).fetchall() == catalog_before


def test_reset_covers_every_table_with_a_member_id():
    owned = {t.name for t in Base.metadata.sorted_tables if 'member_id' in t.c}
    source = Path(seed_demo.__file__).read_text()
    for name in owned:
        model = next(m for m in Base.registry.mappers if m.local_table.name == name).class_.__name__
        assert f'delete({model})' in source, name
