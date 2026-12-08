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
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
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
    return entry.source == 'manual_quick' and abs(entry.kcal - (4 * entry.protein + 4 * entry.carbs + 9 * entry.fat)) > Decimal('0.2') * entry.kcal


def serialized(entry):
    return {'id': entry.id, 'date': entry.date, 'meal_id': entry.meal_id,
            'name': entry.name, 'source': entry.source, 'quantity': entry.quantity,
            'unit': entry.unit, **{key: getattr(entry, key) for key in MACROS},
            'coherence_warning': warning(entry)}
