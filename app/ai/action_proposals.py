"""Rebuild untrusted provider proposals from member and catalog data."""
from sqlalchemy import select

from app.catalog.service import scope
from app.models import Exercise, NutritionEntry, NutritionFood, NutritionMeal
from app.nutrition.calc import MACROS, compute, number, strict_date, today


def _name(value):
    return value.strip().casefold() if isinstance(value, str) else ''


def build(db, member, raw):
    if not isinstance(raw, dict):
        return None, None
    kind = raw.get('type')
    if kind == 'log_meal':
        return _meal(db, member, raw)
    if kind == 'create_routine':
        return _routine(db, member, raw), None
    return None, None


def _meal(db, member, raw):
    day = strict_date(raw.get('date'))
    if day is None or day > today(member):
        return None, '¿Qué día fue la comida? Indica una fecha hasta hoy.'
    meals = db.scalars(select(NutritionMeal).where(NutritionMeal.member_id == member.id)).all()
    meal = next((row for row in meals if _name(row.name) == _name(raw.get('meal'))), None)
    if meal is None:
        return None, '¿En qué comida quieres registrarlo?'
    items = raw.get('entries')
    if not isinstance(items, list) or not 1 <= len(items) <= 10:
        return None, None
    foods = db.scalars(select(NutritionFood).where(NutritionFood.member_id == member.id)).all()
    matches = []
    unmatched = []
    for item in items:
        if not isinstance(item, dict):
            return None, None
        food = next((row for row in foods if _name(row.name) == _name(item.get('name'))), None)
        if food is None:
            if isinstance(item.get('name'), str) and item['name'].strip():
                unmatched.append(item['name'].strip()[:120])
            continue
        quantity = number(item.get('quantity'), positive=True)
        unit = item.get('unit')
        if quantity is None or unit not in (food.basis, 'serving') or (unit == 'serving' and food.serving_size is None):
            return None, None
        entry = NutritionEntry(quantity=quantity, unit=unit, basis=food.basis,
                               serving_size=food.serving_size,
                               **{'base_' + key: getattr(food, key) for key in MACROS})
        compute(entry)
        matches.append({'food_id': str(food.id), 'name': food.name,
                        'quantity': float(quantity), 'unit': unit,
                        **{key: float(getattr(entry, key)) if getattr(entry, key) is not None else None
                           for key in MACROS}})
    extra = raw.get('unmatched', [])
    if isinstance(extra, list):
        unmatched.extend(value.strip()[:120] for value in extra
                         if isinstance(value, str) and value.strip())
    if not matches:
        return None, None
    return {'type': 'log_meal', 'payload': {'date': day.isoformat(), 'meal_id': str(meal.id),
            'entries': matches, 'unmatched': list(dict.fromkeys(unmatched))}}, None


def _routine(db, member, raw):
    name = raw.get('name')
    items = raw.get('exercises')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 255:
        return None
    if not isinstance(items, list) or not 1 <= len(items) <= 10:
        return None
    catalog = db.scalars(select(Exercise).where(scope(member), Exercise.archived_at.is_(None))).all()
    exercises = []
    rejected = []
    for item in items:
        if not isinstance(item, dict):
            return None
        label = item.get('name')
        sets, reps = item.get('sets'), item.get('reps')
        if type(sets) is not int or type(reps) is not int or not 1 <= sets <= 10 or not 1 <= reps <= 100:
            return None
        exercise = next((row for row in catalog if _name(row.name) == _name(label)), None)
        if exercise is None:
            if isinstance(label, str) and label.strip():
                rejected.append(label.strip()[:255])
            continue
        exercises.append({'exercise_id': str(exercise.id), 'name': exercise.name,
                          'sets': sets, 'reps': reps})
    if not exercises:
        return None
    return {'type': 'create_routine', 'payload': {'name': name.strip(),
            'exercises': exercises, 'rejected': rejected}}
