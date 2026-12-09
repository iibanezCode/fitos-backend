import math
import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID

from app import clock
from app.errors import ApiError
from app.progress.service import local_zone

FOUR = Decimal('0.0001')
MACROS = ('kcal', 'protein', 'carbs', 'fat', 'fiber')


def number(value, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or (isinstance(value, float) and not math.isfinite(value)):
        return None
    result = Decimal(str(value))
    if result < 0 or (positive and result == 0) or result >= 100000000 or result.as_tuple().exponent < -4:
        return None
    return result


def strict_date(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def today(member):
    return clock.now().astimezone(local_zone(member)).date()


def identifier(value):
    if not isinstance(value, str):
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


def compute(entry):
    if entry.unit not in (entry.basis, 'serving') or (entry.unit == 'serving' and entry.serving_size is None):
        raise ApiError(422, 'invalid_quantity')
    amount = entry.quantity * (entry.serving_size if entry.unit == 'serving' else 1)
    factor = amount / 100
    for key in MACROS:
        base = getattr(entry, 'base_' + key)
        setattr(entry, key, None if base is None else (base * factor).quantize(FOUR, rounding=ROUND_HALF_UP))


def warning(entry):
    return entry.source == 'manual_quick' and not coherent(entry.kcal, entry.protein, entry.carbs, entry.fat)


def coherent(kcal, protein, carbs, fat):
    return abs(kcal - (4 * protein + 4 * carbs + 9 * fat)) <= Decimal('0.2') * kcal


def serialized(entry):
    return {'id': entry.id, 'recipe_id': entry.recipe_id, 'date': entry.date, 'meal_id': entry.meal_id,
            'name': entry.name, 'source': entry.source, 'quantity': entry.quantity,
            'unit': entry.unit, **{key: getattr(entry, key) for key in MACROS},
            'coherence_warning': warning(entry)}


def recipe_values(ingredients, servings):
    """Compute from current foods, rounding only final batch and serving values."""
    totals = {key: Decimal(0) for key in MACROS}
    any_fiber = False
    partial = False
    rows = []
    for ingredient, food in ingredients:
        factor = ingredient.quantity * (food.serving_size if ingredient.unit == 'serving' else 1) / 100
        values = {key: getattr(food, key) * factor if getattr(food, key) is not None else None for key in MACROS}
        for key in MACROS:
            if values[key] is not None:
                totals[key] += values[key]
        any_fiber |= values['fiber'] is not None
        partial |= values['fiber'] is None
        rows.append({'food_id': food.id, 'name': food.name, 'quantity': ingredient.quantity,
                     'unit': ingredient.unit, 'nutrients': _recipe_nutrients(values, values['fiber'] is not None,
                                                                           values['fiber'] is None)})
    return rows, _recipe_nutrients(totals, any_fiber, partial), _recipe_nutrients(
        {key: value / servings for key, value in totals.items()}, any_fiber, partial)


def _recipe_nutrients(values, any_fiber, partial):
    return {key: (values[key].quantize(FOUR, rounding=ROUND_HALF_UP) if values[key] is not None and (key != 'fiber' or any_fiber) else None)
            for key in MACROS} | {'fiber_partial': partial}
