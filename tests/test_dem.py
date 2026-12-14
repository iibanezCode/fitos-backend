import os
import subprocess
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session as DBSession, sessionmaker

from app import seed_demo
from app.nutrition.calc import MACROS, compute, recipe_values
from app.nutrition.recipes import recipe_items
from app.config import settings
from app.models import (
    AiAction, AiConversation, AiMessage, Base, BodyGoal, BodyMeasurement, CommunityBlock, CommunityReport, CommunityProfile, EmailToken, Exercise, FriendRequest, Friendship, Member, Notification, NutritionEntry,
    ProAuditEvent, ProGrant, ProInvitation, ProRelation,
    NutritionFood, NutritionMeal, NutritionRecipe, NutritionRecipeIngredient, NutritionTarget,
    Routine, RoutineExercise, Session, WeeklySessionTarget, WorkoutSession, WorkoutSessionExercise,
    WorkoutCardioEntry, WorkoutSessionSet,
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
    measurement = BodyMeasurement(member_id=member.id, date=date(2026, 1, 1), weight_kg=Decimal('80.0'))
    weekly = WeeklySessionTarget(member_id=member.id, effective_from=date(2025, 12, 29), sessions_per_week=4)
    goal = BodyGoal(member_id=member.id, weight_kg=Decimal('75.0'), start_kg=Decimal('80.0'), set_on=date(2026, 1, 1))
    community = CommunityProfile(member_id=member.id, pseudonym=uuid.uuid4().hex)
    cardio_exercise = db.scalars(select(Exercise).where(Exercise.kind == 'cardio')).first()
    cardio_routine = Routine(member_id=member.id, name='Cardio', kind='cardio')
    cardio_session = WorkoutSession(member_id=member.id, kind='cardio', routine_name='Cardio', started_at=NOW, finished_at=NOW)
    coach = Member(email=f'pro.{email}', password_hash='x', email_verified_at=NOW, display_name='Coach', account_type='professional', specialty='trainer')
    db.add(coach); db.flush()
    invitation = ProInvitation(member_id=member.id, email=coach.email, scopes=['training'], status='accepted',
                               token_hash=uuid.uuid4().hex, created_at=NOW, expires_at=NOW, professional_id=coach.id)
    db.add(invitation); db.flush()
    relation = ProRelation(member_id=member.id, professional_id=coach.id, invitation_id=invitation.id, started_at=NOW)
    db.add(relation); db.flush()
    grant = ProGrant(relation_id=relation.id, scope='training')
    pro_event = ProAuditEvent(member_id=member.id, professional_id=coach.id, professional_name='Coach', kind='read', scope='training', at=NOW)
    db.add_all([grant, pro_event, action, token, login, measurement, weekly, goal, community, cardio_routine, cardio_session]); db.flush()
    cardio_item = RoutineExercise(routine_id=cardio_routine.id, position=1, exercise_id=cardio_exercise.id, target_duration_s=1800)
    cardio_entry = WorkoutCardioEntry(session_id=cardio_session.id, position=0, exercise_id=cardio_exercise.id,
                                      duration_s=1800, distance_km=Decimal('4.50'))
    db.add_all([cardio_item, cardio_entry]); db.flush()
    rows = [member, routine, routine_exercise, workout, session_exercise, workout_set, food, recipe, meal, target,
            ingredient, entry, conversation, message, action, token, login, measurement, weekly, goal, community,
            coach, invitation, relation, grant, pro_event, cardio_routine, cardio_session, cardio_item, cardio_entry]
    return member, [(type(r), r.id) for r in rows]


def snapshot(db, refs):
    return {(m.__tablename__, i): repr([getattr(db.get(m, i), c.key) for c in m.__table__.columns]) for m, i in refs}


MADRID = ZoneInfo('Europe/Madrid')
ENGLISH = {'the', 'and', 'day', 'with', 'workout', 'legs', 'push', 'pull', 'chest', 'back', 'routine'}


def late(fake_clock):
    """23:30 UTC on 31 Dec 2025 is already 1 Jan 2026 in Madrid, so UTC and local dates differ."""
    fake_clock.value = datetime(2025, 12, 31, 23, 30, tzinfo=timezone.utc)
    return date(2026, 1, 1)


def login(client):
    r = client.post('/api/auth/login', json={'email': seed_demo.DEMO_EMAIL, 'password': seed_demo.DEMO_PASSWORD})
    assert r.status_code == 200


def spanish(text_):
    assert text_ and not ENGLISH & set(text_.lower().replace(':', ' ').replace('.', ' ').split()), text_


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


def test_the_demo_member_can_sign_in(engine, seeded, client, allow):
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


def test_reset_removes_only_the_demo_data(engine, seeded, fake_clock, allow):
    late(fake_clock)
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
        mine = new.id
        routines = list(db.scalars(select(Routine).where(Routine.member_id == mine)))
        assert len(routines) == 4 and sum(r.archived_at is not None for r in routines) == 1
        assert all(db.scalar(select(func.count()).select_from(RoutineExercise).where(RoutineExercise.routine_id == r.id)) >= 4 for r in routines)
        assert db.scalar(select(func.count()).select_from(WorkoutSession).where(
            WorkoutSession.member_id == mine, WorkoutSession.finished_at.is_not(None), WorkoutSession.kind == 'strength')) == 38
        assert db.scalar(select(func.count()).select_from(WorkoutSession).where(
            WorkoutSession.member_id == mine, WorkoutSession.kind == 'cardio')) == 10  # Thursday 1 Jan 00:30: no session today
        assert db.scalar(select(func.count()).select_from(BodyMeasurement).where(BodyMeasurement.member_id == mine)) == 42
        assert db.scalar(select(func.count()).select_from(WeeklySessionTarget).where(WeeklySessionTarget.member_id == mine)) == 1
        assert db.scalar(select(func.count()).select_from(BodyGoal).where(BodyGoal.member_id == mine)) == 1
        assert db.scalar(select(func.count()).select_from(NutritionFood).where(NutritionFood.member_id == mine)) >= 10
        assert db.scalar(select(func.count()).select_from(NutritionRecipe).where(NutritionRecipe.member_id == mine)) == 2
        assert db.scalar(select(func.count()).select_from(NutritionTarget).where(NutritionTarget.member_id == mine)) == 1
        assert db.scalar(select(func.count(func.distinct(NutritionEntry.date))).where(NutritionEntry.member_id == mine)) == 28
        assert db.scalar(select(func.count()).select_from(AiConversation).where(AiConversation.member_id == mine)) == 0
    with engine.connect() as conn:
        assert conn.execute(text('select * from exercises order by id')).fetchall() == catalog_before


def test_reset_covers_every_table_with_a_member_id():
    owned = {t.name for t in Base.metadata.sorted_tables if 'member_id' in t.c}
    source = Path(seed_demo.__file__).read_text()
    for name in owned:
        model = next(m for m in Base.registry.mappers if m.local_table.name == name).class_.__name__
        assert f'delete({model})' in source, name


def test_reset_deletes_the_custom_exercises_of_demo_members(engine, seeded, fake_clock, allow):
    late(fake_clock)
    with DBSession(engine) as db:
        demo, _ = populate(db, seed_demo.DEMO_EMAIL)
        _, ordinary = populate(db, 'ordinary@example.com')
        demo_id = db.scalar(select(Member.id).where(Member.email == seed_demo.DEMO_EMAIL))
        other_id = db.scalar(select(Member.id).where(Member.email == 'ordinary@example.com'))
        used = Exercise(name='Remo propio', member_id=demo_id)
        unused = Exercise(name='Otro propio', member_id=demo_id)
        theirs = Exercise(name='Remo ajeno', member_id=other_id)
        db.add_all([used, unused, theirs]); db.flush()
        routine = db.scalar(select(Routine).where(Routine.member_id == demo_id))
        db.add(RoutineExercise(routine_id=routine.id, position=9, exercise_id=used.id, target_sets=1, target_reps=1))
        workout = db.scalar(select(WorkoutSession).where(WorkoutSession.member_id == demo_id))
        db.add(WorkoutSessionExercise(session_id=workout.id, position=9, exercise_id=used.id))
        db.commit()
        gone, kept = [used.id, unused.id], theirs.id
    with engine.connect() as conn:
        catalog_before = conn.execute(text('select * from exercises where member_id is null order by id')).fetchall()
        conn.exec_driver_sql('PRAGMA foreign_keys=ON')
    try:
        assert run_seed(engine, '--reset') == 0
    finally:
        with engine.connect() as conn:
            conn.exec_driver_sql('PRAGMA foreign_keys=OFF')
    with DBSession(engine) as db:
        assert all(db.get(Exercise, i) is None for i in gone)
        assert db.get(Exercise, kept) is not None
    with engine.connect() as conn:
        assert conn.execute(text('select * from exercises where member_id is null order by id')).fetchall() == catalog_before


def test_the_demo_member_has_routines_in_every_state(engine, seeded, fake_clock, client, allow):
    today = late(fake_clock)
    assert run_seed(engine) == 0
    login(client)
    active = client.get('/api/routines').json()
    archived = client.get('/api/routines', params={'archived': 'true'}).json()
    assert len(active) == 3 and len(archived) == 1
    for item in active + archived:
        detail = client.get(f"/api/routines/{item['id']}").json()
        spanish(detail['name']); spanish(detail['notes'])
        assert len(detail['exercises']) >= 4
        for position, exercise in enumerate(detail['exercises']):
            assert exercise['slug'] and exercise['target_sets'] >= 1 and exercise['target_reps'] >= 1
            spanish(exercise['notes'])
        assert detail['archived'] is (item in archived)
    with DBSession(engine) as db:
        member = db.scalar(select(Member).where(Member.email == seed_demo.DEMO_EMAIL))
        for routine in db.scalars(select(Routine).where(Routine.member_id == member.id)):
            ordered = list(db.scalars(select(RoutineExercise).where(RoutineExercise.routine_id == routine.id)
                                      .order_by(RoutineExercise.position)))
            assert [row.position for row in ordered] == list(range(len(ordered)))
            assert all(db.get(Exercise, row.exercise_id) for row in ordered)
            # The local date (Madrid) is used: created 90 local days before today, not before the UTC date.
            assert routine.created_at.replace(tzinfo=timezone.utc).astimezone(MADRID).date() == today - timedelta(days=90)


def test_the_demo_member_has_twelve_weeks_of_finished_sessions(engine, seeded, fake_clock, client, allow):
    today = late(fake_clock)
    assert run_seed(engine) == 0
    login(client)

    def read():
        items, cursor = [], None
        while True:
            page = client.get('/api/sessions', params={'cursor': cursor} if cursor else {}).json()
            items += page['items']
            cursor = page['next_cursor']
            if cursor is None:
                break
        return [client.get(f"/api/sessions/{item['id']}").json()['session'] for item in items if item['kind'] == 'strength']

    sessions = read()
    assert len(sessions) == 38  # 36 in the 12 complete weeks + Mon and Wed of the current week (Thursday)
    monday = today - timedelta(days=today.weekday())
    first_monday = monday - timedelta(days=84)
    weeks, main = {}, {}
    names = {spec[0]: spec for spec in seed_demo.ROUTINES if not spec[2]}
    for session in sessions:
        started = datetime.fromisoformat(session['started_at'].replace('Z', '+00:00'))
        finished = datetime.fromisoformat(session['finished_at'].replace('Z', '+00:00'))
        local = started.astimezone(MADRID).date()
        # Monday, Wednesday or Friday; none dated today or later
        assert first_monday <= local < today and local.weekday() in (0, 2, 4) and finished <= fake_clock.value and started < finished
        week = (local - first_monday).days // 7
        weeks[week] = weeks.get(week, 0) + 1
        spec = names[session['routine_name']]
        assert [e['slug'] for e in session['exercises']] == [row[0] for row in spec[3]]
        assert all(e['sets'] and all(s['reps'] >= 1 and s['weight_kg'] > 0 for s in e['sets']) for e in session['exercises'])
        main.setdefault(session['routine_name'], {})[week] = session['exercises'][0]['sets'][0]['weight_kg']
    assert weeks == {**{week: 3 for week in range(12)}, 12: 2}
    # the current week holds exactly the Monday and Wednesday before the fixed Thursday
    assert sorted(datetime.fromisoformat(s['started_at'].replace('Z', '+00:00')).astimezone(MADRID).date()
                  for s in sessions if s['started_at'] >= monday.isoformat())[-2:] == [monday, monday + timedelta(days=2)]
    for name, weights in main.items():
        assert weights[11] > weights[0], name
    # progress/week matches the sessions that fall in the local Monday-Sunday week of the fixed day
    inside = [s for s in sessions if monday <= datetime.fromisoformat(s['started_at'].replace('Z', '+00:00')).astimezone(MADRID).date() < monday + timedelta(days=7)]
    week = client.get('/api/progress/week').json()
    cardio_this_week = [i for i in client.get('/api/sessions').json()['items'] if i['kind'] == 'cardio'
                        and datetime.fromisoformat(i['started_at'].replace('Z', '+00:00')).astimezone(MADRID).date() >= monday]
    assert len(inside) == 2 and week['sessions'] == len(inside) + len(cardio_this_week)  # the week counts both kinds
    volume = sum(st['weight_kg'] * st['reps'] for s in inside for e in s['exercises'] for st in e['sets'] if st.get('completed', True))
    assert week['volume_kg'] == pytest.approx(volume, abs=0.01)
    # the same seed on the same day produces the same sessions
    def shape(rows):
        return sorted((r['started_at'], r['finished_at'], r['routine_name'],
                       [(e['slug'], e['sets']) for e in r['exercises']]) for r in rows)
    first = shape(sessions)
    assert run_seed(engine, '--reset') == 0
    login(client)
    assert shape(read()) == first


def test_the_demo_member_has_measurements_and_a_streak(engine, seeded, fake_clock, client, allow):
    today = late(fake_clock)
    assert run_seed(engine) == 0
    login(client)
    body = client.get('/api/progress/body').json()
    assert body['count'] >= 30 and body['trend'] and body['waist_chart'] is True
    assert body['change_kg'] < 0 and body['latest']['date'] == today.isoformat()
    items = client.get('/api/measurements').json()['items']

    def read():
        rows = client.get('/api/measurements').json()['items']
        return sorted((m['date'], m['weight_kg'], m['waist_cm'], m['note']) for m in rows)

    first = read()
    dates = [date.fromisoformat(row[0]) for row in first]
    assert len(items) >= 30 and len(first) == 42
    assert all(today - timedelta(days=90) < d <= today for d in dates)
    assert sum(row[2] is not None for row in first) >= 10
    assert client.get('/api/training/target').json() == {'sessions_per_week': 3, 'next': None}
    with DBSession(engine) as db:
        member = db.scalar(select(Member).where(Member.email == seed_demo.DEMO_EMAIL))
        rows = list(db.scalars(select(WeeklySessionTarget).where(WeeklySessionTarget.member_id == member.id)))
        monday = today - timedelta(days=today.weekday())
        assert [(r.effective_from, r.sessions_per_week) for r in rows] == [(monday - timedelta(days=84), 3)]
    training = client.get('/api/progress/training').json()
    assert training['streak']['current_weeks'] == 12 and training['target']['sessions_per_week'] == 3
    # the same seed on the same day produces the same measurements
    assert run_seed(engine, '--reset') == 0
    login(client)
    assert read() == first


def test_the_demo_member_has_a_weight_goal(engine, seeded, fake_clock, client, allow):
    today = late(fake_clock)
    assert run_seed(engine) == 0
    login(client)
    rows = client.get('/api/measurements').json()['items']
    first = min(rows, key=lambda m: m['date'])
    body = client.get('/api/progress/body').json()
    goal = body['goal']
    assert goal is not None
    # the start and its date are the first seeded measurement, not the latest one the goal API would take
    assert (goal['start_kg'], goal['set_on']) == (first['weight_kg'], first['date'])
    assert goal['set_on'] == (today - timedelta(days=82)).isoformat() and goal['start_kg'] == 84.3
    # a loss below the latest weight, not reached, with what remains computed from the current weight
    assert goal['weight_kg'] == 77.0 and goal['weight_kg'] < body['latest']['weight_kg'] < goal['start_kg']
    current = Decimal(str(body['trend'][-1]['weight_kg']))
    assert goal['reached'] is False
    assert goal['remaining_kg'] > 0 and Decimal(str(goal['remaining_kg'])) == abs(current - Decimal('77.0')).quantize(Decimal('0.1'))
    assert 0 < goal['progress'] < 1
    assert (goal['remaining_kg'], goal['progress']) == (2.7, 0.63)
    with DBSession(engine) as db:
        member = db.scalar(select(Member).where(Member.email == seed_demo.DEMO_EMAIL))
        assert db.scalar(select(func.count()).select_from(BodyGoal).where(BodyGoal.member_id == member.id)) == 1
    # a second run changes nothing (the dump is taken after signing in, which writes a session row)
    before = dump(engine)
    assert run_seed(engine) == 0
    assert dump(engine) == before
    assert client.get('/api/progress/body').json()['goal'] == goal


def test_the_demo_member_has_a_target_foods_recipes_and_logged_days(engine, seeded, fake_clock, client, allow):
    today = late(fake_clock)
    assert run_seed(engine) == 0
    login(client)
    foods = client.get('/api/nutrition/foods').json()
    assert len(foods) >= 10 and all(f['source'] == 'manual' for f in foods)
    food_names = {f['name'] for f in foods}
    recipes = client.get('/api/nutrition/recipes').json()
    assert len(recipes) >= 2
    for recipe in recipes:
        detail = client.get(f"/api/nutrition/recipes/{recipe['id']}").json()
        assert detail['ingredients'] and {i['name'] for i in detail['ingredients']} <= food_names
    first = today - timedelta(days=27)
    targets = client.get('/api/nutrition/targets').json()
    assert len(targets) == 1 and targets[0]['effective_from'] == first.isoformat() and targets[0]['effective_to'] is None
    assert targets[0]['kcal'] > 0 and targets[0]['protein'] > 0 and targets[0]['carbs'] > 0 and targets[0]['fat'] > 0
    assert client.get('/api/nutrition/target').json()['target']['id'] == targets[0]['id']
    recipe_days = 0
    for index in range(28):
        day = first + timedelta(days=index)
        summary = client.get('/api/nutrition/day', params={'date': day.isoformat()}).json()
        filled = [meal for meal in summary['meals'] if meal['entries']]
        assert len(filled) >= 3, day
        recipe_days += any(e['recipe_id'] for meal in filled for e in meal['entries'])
        assert 0.75 * targets[0]['kcal'] <= summary['totals']['kcal'] <= 1.15 * targets[0]['kcal'], day
        assert summary['target']['id'] == targets[0]['id']
    assert 0 < recipe_days < 28
    with DBSession(engine) as db:
        member = db.scalar(select(Member).where(Member.email == seed_demo.DEMO_EMAIL))
        entries = list(db.scalars(select(NutritionEntry).where(NutritionEntry.member_id == member.id)))
        assert {e.date for e in entries} == {first + timedelta(days=i) for i in range(28)}
        for entry in entries:
            if entry.recipe_id:
                recipe = db.get(NutritionRecipe, entry.recipe_id)
                per_serving = recipe_values(recipe_items(db, recipe), recipe.servings)[2]
                assert all(getattr(entry, 'base_' + key) == per_serving[key] for key in MACROS)
            else:
                food = db.get(NutritionFood, entry.food_id)
                assert all(getattr(entry, 'base_' + key) == getattr(food, key) for key in MACROS)
            expected = NutritionEntry(unit=entry.unit, quantity=entry.quantity, basis=entry.basis, serving_size=entry.serving_size,
                                      **{'base_' + key: getattr(entry, 'base_' + key) for key in MACROS})
            compute(expected)
            assert all(getattr(expected, key) == getattr(entry, key) for key in MACROS)


def test_reset_removes_demo_friend_requests_and_friendships(engine, seeded, fake_clock, allow):
    late(fake_clock)
    with DBSession(engine) as db:
        (demo, _), (other_demo, _) = populate(db, seed_demo.DEMO_EMAIL), populate(db, 'otro@demo.fitos.local')
        (one, _), (two, _) = populate(db, 'one@example.com'), populate(db, 'two@example.com')
        def link(a, b):
            low, high = sorted((a.id, b.id), key=lambda v: v.int)
            db.add(Friendship(member_low_id=low, member_high_id=high, since=NOW))
        link(demo, one)
        link(one, two)
        db.add_all([FriendRequest(sender_id=other_demo.id, recipient_id=one.id, status='pending', created_at=NOW),
                    FriendRequest(sender_id=two.id, recipient_id=demo.id, status='declined', created_at=NOW),
                    FriendRequest(sender_id=one.id, recipient_id=two.id, status='pending', created_at=NOW)])
        db.commit()
        keep = (one.id, two.id)
    assert run_seed(engine, '--reset') == 0
    with DBSession(engine) as db:
        friendships = db.scalars(select(Friendship)).all()
        assert [{f.member_low_id, f.member_high_id} for f in friendships] == [set(keep)]
        requests = db.scalars(select(FriendRequest)).all()
        assert [(r.sender_id, r.recipient_id) for r in requests] == [keep]


def test_reset_removes_demo_blocks_and_notifications(engine, seeded, fake_clock, allow):
    late(fake_clock)
    with DBSession(engine) as db:
        (demo, _), (other_demo, _) = populate(db, seed_demo.DEMO_EMAIL), populate(db, 'otro@demo.fitos.local')
        (one, _), (two, _) = populate(db, 'one@example.com'), populate(db, 'two@example.com')
        db.add_all([CommunityBlock(blocker_id=demo.id, blocked_id=one.id, created_at=NOW),
                    CommunityBlock(blocker_id=one.id, blocked_id=other_demo.id, created_at=NOW),
                    CommunityBlock(blocker_id=one.id, blocked_id=two.id, created_at=NOW)])
        db.add_all([Notification(member_id=one.id, actor_id=demo.id, type='friend_request_received', group_name='social', created_at=NOW),
                    Notification(member_id=demo.id, actor_id=two.id, type='friend_request_accepted', group_name='social', created_at=NOW),
                    Notification(member_id=two.id, actor_id=one.id, type='friend_request_received', group_name='social', created_at=NOW)])
        db.commit()
        keep = (one.id, two.id)
    assert run_seed(engine, '--reset') == 0
    with DBSession(engine) as db:
        assert [(b.blocker_id, b.blocked_id) for b in db.scalars(select(CommunityBlock))] == [keep]
        assert [(n.member_id, n.actor_id) for n in db.scalars(select(Notification))] == [(two.id, one.id)]


def test_reset_removes_demo_reports(engine, seeded, fake_clock, allow):
    late(fake_clock)
    with DBSession(engine) as db:
        (demo, _), (one, _), (two, _) = (populate(db, e) for e in (seed_demo.DEMO_EMAIL, 'one@example.com', 'two@example.com'))
        db.add_all([CommunityReport(reporter_id=demo.id, reported_id=one.id, reported_handle='one', reason='spam', created_at=NOW),
                    CommunityReport(reporter_id=one.id, reported_id=demo.id, reported_handle='demo', reason='other', created_at=NOW),
                    CommunityReport(reporter_id=one.id, reported_id=two.id, reported_handle='two', reason='other', created_at=NOW)])
        db.commit()
        keep = (one.id, two.id)
    assert run_seed(engine, '--reset') == 0
    with DBSession(engine) as db:
        assert [(r.reporter_id, r.reported_id) for r in db.scalars(select(CommunityReport))] == [keep]


def test_the_demo_member_has_cardio_sessions_in_the_recent_weeks(engine, seeded, fake_clock, client, allow):
    fake_clock.value = datetime(2026, 12, 11, 11, 0, tzinfo=timezone.utc)  # Friday 11 December 2026, 12:00 in Madrid
    assert run_seed(engine) == 0
    login(client)
    items, cursor = [], None
    while True:
        page = client.get('/api/sessions', params={'cursor': cursor} if cursor else {}).json()
        items += page['items']
        cursor = page['next_cursor']
        if cursor is None:
            break
    cardio = [i for i in items if i['kind'] == 'cardio']
    local = lambda i: datetime.fromisoformat(i['started_at'].replace('Z', '+00:00')).astimezone(MADRID)
    expected = ([date(2026, 12, 8) - timedelta(days=7 * k) for k in range(6, 0, -1)]
                + [date(2026, 12, 5) - timedelta(days=7 * k) for k in range(2, -1, -1)] + [date(2026, 12, 8), date(2026, 12, 11)])
    assert len(cardio) == 11 and sorted(local(i).date() for i in cardio) == sorted(expected)
    today_item = max(cardio, key=lambda i: i['started_at'])
    assert (local(today_item).date(), local(today_item).hour, local(today_item).minute) == (date(2026, 12, 11), 7, 0)
    details = [client.get(f"/api/sessions/{i['id']}").json()['session'] for i in cardio]
    slugs = {e['slug'] for d in details for e in d['entries']}
    assert {'running', 'walking', 'cycling', 'elliptical'} <= slugs
    assert any(len(d['entries']) == 2 for d in details)
    assert any(d['distance_km'] is None for d in details if [e['slug'] for e in d['entries']] == ['elliptical'])
    assert sum(d['distance_km'] is None for d in details) == 1
    for d in details:
        assert 60 <= d['duration_s'] <= 86400
        for e in d['entries']:
            assert 60 <= e['duration_s'] <= 86400
            assert e['distance_km'] is None or (0.01 <= e['distance_km'] <= 1000 and round(e['distance_km'], 2) == e['distance_km'])
            assert e['avg_hr'] is None or 30 <= e['avg_hr'] <= 250
            assert e['notes'] is None or len(e['notes']) <= 500
        assert d['started_at'] and datetime.fromisoformat(d['finished_at'].replace('Z', '+00:00')) <= fake_clock.value
    todays = client.get('/api/sessions/today').json()
    assert [t['id'] for t in todays if t['kind'] == 'cardio'] == [today_item['id']]
    figures = client.get('/api/progress/cardio').json()
    assert figures['weeks'][-1]['sessions'] == 2 and figures['sessions'] == 11
    # strength sessions and the streak keep the figures of DEM-005 and DEM-010
    strength = [i for i in items if i['kind'] == 'strength']
    assert len(strength) == 38  # 36 in the complete weeks plus Monday and Wednesday of the current week
    training = client.get('/api/progress/training').json()
    assert training['streak']['current_weeks'] == 12


def test_reset_removes_the_cardio_data_of_the_demo_member_only(engine, seeded, fake_clock, allow):
    fake_clock.value = datetime(2026, 12, 11, 11, 0, tzinfo=timezone.utc)
    with engine.connect() as conn:  # the shared in-memory connection now enforces foreign keys
        conn.exec_driver_sql('PRAGMA foreign_keys=ON')
    with DBSession(engine) as db:
        _, ordinary = populate(db, 'ordinary@example.com')
        _, demo_refs = populate(db, seed_demo.DEMO_EMAIL)
        db.commit()
        ordinary_before = snapshot(db, ordinary)
        assert any(m is WorkoutCardioEntry for m, _ in demo_refs) and any(m is Routine for m, _ in demo_refs)
    for _ in range(2):  # a repeated reset leaves no leftovers either
        assert run_seed(engine, '--reset') == 0
        with DBSession(engine) as db:
            assert all(db.get(m, i) is None for m, i in demo_refs)
            demo = db.scalar(select(Member).where(Member.email == seed_demo.DEMO_EMAIL))
            demo_sessions = list(db.scalars(select(WorkoutSession).where(WorkoutSession.member_id == demo.id, WorkoutSession.kind == 'cardio')))
            assert len(demo_sessions) == 11
            ordinary_session = next(i for m, i in ordinary if m is WorkoutSession and db.get(m, i).kind == 'cardio')
            entries = db.scalars(select(WorkoutCardioEntry)).all()
            owners = {db.get(WorkoutSession, e.session_id) for e in entries}
            assert None not in owners and {o.member_id for o in owners} <= {demo.id, db.get(WorkoutSession, ordinary_session).member_id}
            assert len(entries) == len([e for e in entries if e.session_id in {s.id for s in demo_sessions}]) + 1
            assert snapshot(db, ordinary) == ordinary_before
    # every table that hangs from a member-owned table is deleted by the reset too
    source = Path(seed_demo.__file__).read_text()
    for table in Base.metadata.sorted_tables:
        if any(fk.column.table.name in ('workout_sessions', 'routines') for fk in table.foreign_keys):
            model = next(m for m in Base.registry.mappers if m.local_table is table).class_.__name__
            assert f'delete({model})' in source, table.name


def test_the_demo_seed_links_a_demo_trainer(engine, seeded, fake_clock, allow, monkeypatch):
    from app import mail
    from app.pro import service as pro_service
    box = mail.Outbox()
    monkeypatch.setattr(mail, 'mailer', box)
    monkeypatch.setattr(settings, 'professional_enabled', True)
    monkeypatch.setattr(settings, 'public_url', 'http://fitos.test')
    assert run_seed(engine) == 0
    after_first = dump(engine)
    assert run_seed(engine) == 0
    assert dump(engine) == after_first  # the second run adds nothing, not even a token hash
    assert len(box.invitations) == 1
    recipient, _, body = box.invitations[0]
    with DBSession(engine) as db:
        demo = db.scalar(select(Member).where(Member.email == seed_demo.DEMO_EMAIL))
        trainers = list(db.scalars(select(Member).where(Member.account_type == 'professional')))
        assert len(trainers) == 1 and trainers[0].email.endswith('@' + seed_demo.DEMO_DOMAIN)
        relations = list(db.scalars(select(ProRelation).where(ProRelation.member_id == demo.id)))
        assert len(relations) == 1 and relations[0].status == 'active' and relations[0].professional_id == trainers[0].id
        assert pro_service.grants_of(db, relations[0]) == ['training', 'progress']
        pending = list(db.scalars(select(ProInvitation).where(ProInvitation.member_id == demo.id, ProInvitation.status == 'pending')))
        assert len(pending) == 1 and pending[0].email == recipient
        token = body.split('/invitacion/')[1].split()[0]
        assert pending[0].token_hash == pro_service.tokens.hash_token(token)
    assert demo.display_name in body and 'http://fitos.test/invitacion/' in body
    for secret in ('training', 'nutrition', 'progress', 'kg'):
        assert secret not in body
    # reset removes the trainer, the relation and the invitations together with the demo member
    assert run_seed(engine, '--reset') == 0
    with DBSession(engine) as db:
        assert len(list(db.scalars(select(Member).where(Member.account_type == 'professional')))) == 1
        assert db.scalar(select(func.count()).select_from(ProRelation)) == 1
        assert db.scalar(select(func.count()).select_from(ProInvitation)) == 2
        assert db.scalar(select(func.count()).select_from(Member).where(Member.email.like('%@demo.fitos.local'))) == 2
    assert len(box.invitations) == 2


def test_the_demo_seed_adds_no_professional_data_while_the_flag_is_off(engine, seeded, fake_clock, allow, monkeypatch):
    from app import mail
    box = mail.Outbox()
    monkeypatch.setattr(mail, 'mailer', box)
    assert settings.professional_enabled is False
    assert run_seed(engine) == 0
    with DBSession(engine) as db:
        assert db.scalar(select(func.count()).select_from(Member)) == 1
        for model in (ProRelation, ProGrant, ProInvitation, ProAuditEvent):
            assert db.scalar(select(func.count()).select_from(model)) == 0
    assert box.invitations == []
    # turning the flag on later completes the existing demo member without touching its data
    monkeypatch.setattr(settings, 'professional_enabled', True)
    before = dump(engine)
    assert run_seed(engine) == 0
    after = dump(engine)
    assert {k for k in after if after[k] != before[k]} == {'members', 'pro_relations', 'pro_grants', 'pro_invitations', 'pro_audit_events'}
    assert len(box.invitations) == 1
