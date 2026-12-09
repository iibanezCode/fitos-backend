from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.read_tools import (find_exercise, find_food, nutrition_summary, resolve_range,
                               workout_summary)
from app.models import (Exercise, Member, NutritionEntry, NutritionMeal, NutritionFood,
                        Routine, WorkoutSession, WorkoutSessionExercise, WorkoutSessionSet)
from app.progress.service import local_zone

TODAY = date(2026, 1, 1)


def make_member(engine, email='read@example.com', timezone_name='Europe/Madrid'):
    with Session(engine, expire_on_commit=False) as db:
        row = Member(email=email, password_hash='hash', timezone=timezone_name, units='kg')
        db.add(row)
        db.commit()
        return row


def add_session(engine, member, started, weights=((10, 5),)):
    with Session(engine, expire_on_commit=False) as db:
        exercise = db.scalars(select(Exercise)).first()
        routine = Routine(member_id=member.id, name='Fuerza', notes='Nota privada')
        db.add(routine)
        db.flush()
        session = WorkoutSession(member_id=member.id, routine_id=routine.id, routine_name='Fuerza',
                                 started_at=started, finished_at=started + timedelta(minutes=30))
        db.add(session)
        db.flush()
        row = WorkoutSessionExercise(session_id=session.id, position=0, exercise_id=exercise.id,
                                     notes='Nota de serie')
        db.add(row)
        db.flush()
        for position, (weight, reps) in enumerate(weights):
            db.add(WorkoutSessionSet(session_exercise_id=row.id, position=position,
                                     weight_kg=Decimal(str(weight)), reps=reps, completed=True))
        db.commit()
        return session.id


def add_meal(engine, member):
    with Session(engine) as db:
        meal = NutritionMeal(member_id=member.id, name='Desayuno', position=0)
        db.add(meal)
        db.commit()
        return meal.id


def add_food(engine, member, name='Avena'):
    with Session(engine) as db:
        food = NutritionFood(member_id=member.id, name=name, basis='g', kcal=389,
                             protein=16.9, carbs=66.3, fat=6.9, source='manual')
        db.add(food)
        db.commit()
        return food


def test_read_tools_apply_local_ranges_and_scopes(engine, seeded, fake_clock):
    member = make_member(engine)
    other = make_member(engine, 'other@example.com')
    late = datetime(2025, 12, 31, 23, 30, tzinfo=timezone.utc)
    add_session(engine, member, late, ((10, 5), (20, 5)))
    add_session(engine, other, datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc), ((50, 5),))

    assert resolve_range(member, {'from': '2025-10-04', 'to': '2026-01-01'}) == (
        date(2025, 10, 4), TODAY)
    assert resolve_range(member, {'from': '2025-10-03', 'to': '2026-01-01'}) is None
    assert resolve_range(member, {'from': '2025-12-31', 'to': '2026-01-02'}) is None
    assert resolve_range(member, {'from': '2026-01-01', 'to': '2025-12-31'}) is None
    assert resolve_range(member, {'from': '2026-13-01', 'to': '2026-01-01'}) is None

    with Session(engine) as db:
        inside = workout_summary(db, member, TODAY, TODAY)
        outside = workout_summary(db, member, date(2025, 12, 31), date(2025, 12, 31))
        kept = workout_summary(db, other, TODAY, TODAY)
    assert inside.ok and inside.data['count'] == 1
    assert inside.from_date == inside.to_date == TODAY
    assert {fact['label'] for fact in inside.facts} == {'Entrenamientos', 'Series', 'Volumen total'}
    assert [source['kind'] for source in inside.sources] == ['workout']
    assert outside.data['count'] == 0 and outside.facts == () and outside.sources == ()
    assert kept.data['count'] == 1 and kept.sources[0]['id'] != inside.sources[0]['id']


def test_an_invalid_range_is_never_read(engine, seeded, fake_clock, monkeypatch):
    member = make_member(engine)
    add_session(engine, member, datetime(2025, 12, 31, 12, 0, tzinfo=timezone.utc))
    calls = []
    def read(*args):
        calls.append(args)
        raise AssertionError('read outside a valid range')
    monkeypatch.setattr('app.ai.read_tools.workout_summary', read)
    from app.ai.read_tools import ToolResult, run_tools
    results = run_tools(None, member, {'range': {'from': '2025-01-01', 'to': '2025-12-31'},
                                       'tools': [{'name': 'workout_summary'}]})
    assert [(result.name, result.code) for result in results] == [('workout_summary', 'invalid_range')]
    assert not calls


def test_missing_data_is_reported_without_zeroes(engine, seeded, fake_clock):
    member = make_member(engine)
    with Session(engine) as db:
        workout = workout_summary(db, member, TODAY, TODAY)
        nutrition = nutrition_summary(db, member, TODAY, TODAY)
    assert workout.facts == () and workout.sources == ()
    assert workout.data['count'] == 0
    assert nutrition.facts == () and nutrition.sources == ()
    assert nutrition.data['days_count'] == 0 and nutrition.data['totals']['protein'] == 0.0


def test_nutrition_sums_days_and_averages_in_the_profile_zone(engine, seeded, fake_clock):
    member = make_member(engine)
    meal = add_meal(engine, member)
    with Session(engine) as db:
        for day, protein in ((date(2025, 12, 30), 20), (date(2025, 12, 31), 40)):
            db.add(NutritionEntry(member_id=member.id, meal_id=meal, date=day, source='manual',
                                  name='Comida', unit='g', quantity=100, kcal=200,
                                  protein=protein, carbs=10, fat=5, fiber=2))
        db.commit()
        result = nutrition_summary(db, member, date(2025, 12, 26), TODAY)
    assert result.data['days_count'] == 2
    assert result.data['totals']['protein'] == 60.0
    assert result.data['daily_average']['protein'] == 30.0
    assert [source for source in result.sources] == [
        {'kind': 'nutrition_day', 'date': '2025-12-30'},
        {'kind': 'nutrition_day', 'date': '2025-12-31'}]
    assert {'Calorías totales', 'Proteína total', 'Proteína media diaria'} <= {
        fact['label'] for fact in result.facts}


def test_searches_stay_in_their_own_scope(engine, seeded, fake_clock):
    member = make_member(engine)
    other = make_member(engine, 'other@example.com')
    add_food(engine, member, 'Avena')
    add_food(engine, other, 'Avena de otro')
    with Session(engine) as db:
        found = find_food(db, member, {'query': 'avena'})
        missing = find_food(db, member, {'query': 'quinoa'})
        exercises = find_exercise(db, member, {'query': 'press'})
        nothing = find_exercise(db, member, {'query': 'zzz'})
    assert [match['name'] for match in found.data['matches']] == ['Avena']
    assert found.data['matched'] is True
    assert missing.data == {'matches': [], 'matched': False, 'query': 'quinoa'}
    assert 'Press banca' in [match['name'] for match in exercises.data['matches']]
    assert nothing.data['matched'] is False
