"""Saving an Open Food Facts product as the member's own food, and finding the member's copies."""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.errors import ApiError
from app.models import NutritionFood
from app.nutrition import foods
from app.off.product import to_product

VALUE_KEYS = ('name', 'basis', 'kcal', 'protein', 'carbs', 'fat', 'fiber', 'serving_size')


def copy_of(db, member, code):
    return db.scalar(select(NutritionFood).where(
        NutritionFood.member_id == member.id, NutritionFood.barcode == code))


def saved_ids(db, member, codes):
    codes = [code for code in set(codes) if code]
    if not codes:
        return {}
    rows = db.execute(select(NutritionFood.barcode, NutritionFood.id).where(
        NutritionFood.member_id == member.id, NutritionFood.barcode.in_(codes))).all()
    return dict(rows)


def parse_request(body, barcode):
    if not isinstance(body, dict) or not isinstance(body.get('code'), str) or not barcode.fullmatch(body['code']):
        raise ApiError(422, 'invalid_barcode')
    overrides = body.get('overrides')
    if overrides is None:
        overrides = {}
    if not isinstance(overrides, dict):
        raise ApiError(422, 'invalid_food', fields=['overrides'])
    return body['code'], overrides


def save(db, member, code, raw, overrides):
    """Create the copy from the product values and the member's corrections only."""
    product = to_product(code, raw)
    values = {key: product[key] for key in VALUE_KEYS if product[key] is not None}
    values.update({key: value for key, value in overrides.items() if key in VALUE_KEYS})
    values = foods.validate(values, creating=True)
    food = NutritionFood(member_id=member.id, source='off', brand=product['brand'], barcode=code, **values)
    db.add(food)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = copy_of(db, member, code)
        if existing is None:
            raise
        raise ApiError(409, 'food_exists', id=str(existing.id))
    db.refresh(food)
    return food
