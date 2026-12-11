import math
import re
from decimal import Decimal, InvalidOperation

FIELDS = 'code,product_name,brands,quantity,serving_quantity,nutriments'
ATTRIBUTION = 'Datos de Open Food Facts (ODbL)'
LIQUID = re.compile(r'\d\s*(ml|cl|l)\s*$', re.IGNORECASE)
FOUR = Decimal('0.0001')


def number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            value = Decimal(value.strip())
        except InvalidOperation:
            return None
    elif isinstance(value, (int, float)):
        value = Decimal(str(value))
    else:
        return None
    if not value.is_finite() or value < 0 or value >= 100000000:
        return None
    return float(value.quantize(FOUR))


def _text(value, limit=120):
    return value.strip()[:limit] if isinstance(value, str) else ''


def has_name(raw):
    return bool(_text(raw.get('product_name')))


def to_product(code, raw):
    nutriments = raw.get('nutriments') if isinstance(raw.get('nutriments'), dict) else {}
    kcal = number(nutriments.get('energy-kcal_100g'))
    protein = number(nutriments.get('proteins_100g'))
    carbs = number(nutriments.get('carbohydrates_100g'))
    fat = number(nutriments.get('fat_100g'))
    fiber = number(nutriments.get('fiber_100g'))
    serving = number(raw.get('serving_quantity'))
    values = {'kcal': kcal, 'protein': protein, 'carbs': carbs, 'fat': fat}
    missing = [key for key in ('kcal', 'protein', 'carbs', 'fat') if values[key] is None]
    brands = raw.get('brands')
    brand = _text(brands.split(',')[0]) if isinstance(brands, str) else ''
    quantity = raw.get('quantity')
    warning = False
    if not missing:
        warning = abs(kcal - (4 * protein + 4 * carbs + 9 * fat)) > 0.2 * kcal
    return {
        'code': code,
        'name': _text(raw.get('product_name')),
        'brand': brand or None,
        'basis': 'ml' if isinstance(quantity, str) and LIQUID.search(quantity.strip()) else 'g',
        'kcal': kcal, 'protein': protein, 'carbs': carbs, 'fat': fat, 'fiber': fiber,
        'serving_size': serving if serving is not None and serving > 0 else None,
        'complete': not missing,
        'missing': missing,
        'coherence_warning': warning,
        'source_url': f'https://world.openfoodfacts.org/product/{code}',
        'attribution': ATTRIBUTION,
        'saved_food_id': None,
    }
