import math
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.auth.deps import current_member
from app.db import get_db
from app.errors import ApiError
from app.models import NutritionFood, NutritionEntry, NutritionRecipe, NutritionRecipeIngredient
from app.nutrition.schemas import FoodOut
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api/nutrition', tags=['nutrition'], dependencies=[Depends(csrf_dependency)])
REQUIRED = ('name', 'basis', 'kcal', 'protein', 'carbs', 'fat')
NUMBERS = ('kcal', 'protein', 'carbs', 'fat', 'fiber', 'serving_size')
FIELDS = set(REQUIRED) | {'fiber', 'serving_size'}


def validate(raw, creating=False):
    if not isinstance(raw, dict):
        raise ApiError(422, 'invalid_request')
    values = {key: value for key, value in raw.items() if key in FIELDS}
    bad = []
    if creating:
        bad.extend(key for key in REQUIRED if key not in values)
    elif not values:
        raise ApiError(422, 'invalid_food', fields=[])
    if 'name' in values:
        value = values['name']
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= 120:
            bad.append('name')
        else:
            values['name'] = value.strip()
    if 'basis' in values and values['basis'] not in ('g', 'ml'):
        bad.append('basis')
    for key in NUMBERS:
        if key not in values:
            continue
        value = values[key]
        if value is None and key in ('fiber', 'serving_size'):
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or (isinstance(value, float) and not math.isfinite(value)):
            bad.append(key)
            continue
        number = Decimal(str(value))
        if number < 0 or number >= 100000000 or (key == 'serving_size' and number <= 0) or number.as_tuple().exponent < -4:
            bad.append(key)
        else:
            values[key] = number
    if bad:
        raise ApiError(422, 'invalid_food', fields=list(dict.fromkeys(bad)))
    return values


def food_or_404(db, member, identifier):
    try:
        food_id = UUID(identifier)
    except ValueError:
        raise ApiError(404, 'not_found')
    food = db.scalar(select(NutritionFood).where(NutritionFood.id == food_id, NutritionFood.member_id == member.id))
    if food is None:
        raise ApiError(404, 'not_found')
    return food


@router.get('/foods', response_model=list[FoodOut])
def list_foods(q: str = '', member=Depends(current_member), db: Session = Depends(get_db)):
    query = select(NutritionFood).where(NutritionFood.member_id == member.id)
    search = q.strip().lower()
    if search:
        escaped = search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        query = query.where(func.lower(NutritionFood.name).like(f'%{escaped}%', escape='\\'))
    return db.scalars(query.order_by(func.lower(NutritionFood.name), NutritionFood.id)).all()


@router.post('/foods', response_model=FoodOut, status_code=201)
def create_food(body: object = Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    values = validate(body, creating=True)
    food = NutritionFood(member_id=member.id, source='manual', **values)
    db.add(food)
    db.commit()
    db.refresh(food)
    return food


@router.patch('/foods/{id}', response_model=FoodOut)
def update_food(id: str, body: object = Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    food = food_or_404(db, member, id)
    values = validate(body)
    for key, value in values.items():
        setattr(food, key, value)
    db.commit()
    db.refresh(food)
    return food


@router.delete('/foods/{id}', status_code=204)
def delete_food(id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    food = food_or_404(db, member, id)
    names = db.scalars(select(NutritionRecipe.name).join(
        NutritionRecipeIngredient, NutritionRecipeIngredient.recipe_id == NutritionRecipe.id).where(
        NutritionRecipe.member_id == member.id, NutritionRecipeIngredient.food_id == food.id
    ).order_by(func.lower(NutritionRecipe.name), NutritionRecipe.name)).all()
    if names:
        raise ApiError(409, 'food_in_recipe', recipes=names)
    db.execute(update(NutritionEntry).where(NutritionEntry.member_id == member.id, NutritionEntry.food_id == food.id).values(food_id=None))
    db.delete(food)
    db.commit()
    return Response(status_code=204)
