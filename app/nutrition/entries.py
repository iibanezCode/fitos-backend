from fastapi import APIRouter, Body, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import current_member
from app.db import get_db
from app.errors import ApiError
from app.models import NutritionEntry, NutritionFood, NutritionMeal, NutritionRecipe
from app.nutrition.calc import MACROS, compute, identifier, number, recipe_values, serialized, strict_date, today
from app.nutrition.meals import ensure_defaults
from app.nutrition.recipes import recipe_items
from app.nutrition.schemas import EntryOut
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api/nutrition', tags=['nutrition'], dependencies=[Depends(csrf_dependency)])


def entry_or_404(db, member, value):
    key = identifier(value)
    entry = db.scalar(select(NutritionEntry).where(NutritionEntry.id == key, NutritionEntry.member_id == member.id)) if key else None
    if entry is None:
        raise ApiError(404, 'not_found')
    return entry


def meal_or_404(db, member, key):
    ensure_defaults(db, member)
    meal = db.scalar(select(NutritionMeal).where(NutritionMeal.id == key, NutritionMeal.member_id == member.id))
    if meal is None:
        raise ApiError(404, 'not_found')
    return meal


def common(body, member, quick=False):
    if not isinstance(body, dict):
        raise ApiError(422, 'invalid_request')
    fields = ['date', 'meal_id'] + (['kcal', 'protein', 'carbs', 'fat'] if quick else ['food_id', 'quantity', 'unit'])
    bad = [key for key in fields if key not in body]
    parsed_date = strict_date(body.get('date'))
    meal_id = identifier(body.get('meal_id'))
    if 'date' in body and parsed_date is None: bad.append('date')
    if 'meal_id' in body and meal_id is None: bad.append('meal_id')
    if not quick:
        if 'food_id' in body and identifier(body['food_id']) is None: bad.append('food_id')
        if 'unit' in body and body['unit'] not in ('g', 'ml', 'serving'): bad.append('unit')
        if 'quantity' in body and (isinstance(body['quantity'], bool) or not isinstance(body['quantity'], (int, float))): bad.append('quantity')
    else:
        for key in MACROS:
            if key in ('kcal', 'protein', 'carbs', 'fat') and body.get(key) is None and key not in bad: bad.append(key)
            if key in body and body[key] is not None and number(body[key], positive=key == 'kcal') is None: bad.append(key)
        if 'label' in body and body['label'] is not None and (not isinstance(body['label'], str) or not 1 <= len(body['label'].strip()) <= 120): bad.append('label')
    if bad:
        raise ApiError(422, 'invalid_entry', fields=list(dict.fromkeys(bad)))
    if parsed_date > today(member):
        raise ApiError(422, 'future_date')
    return parsed_date, meal_id


@router.post('/entries', response_model=EntryOut, status_code=201)
def create_entry(body: object = Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    day, meal_id = common(body, member)
    meal_or_404(db, member, meal_id)
    food_id = identifier(body['food_id'])
    food = db.scalar(select(NutritionFood).where(NutritionFood.id == food_id, NutritionFood.member_id == member.id))
    if food is None: raise ApiError(404, 'not_found')
    quantity = number(body['quantity'], positive=True)
    if quantity is None: raise ApiError(422, 'invalid_quantity')
    entry = NutritionEntry(member_id=member.id, meal_id=meal_id, food_id=food.id, date=day,
                           source='manual', name=food.name, unit=body['unit'], quantity=quantity,
                           basis=food.basis, serving_size=food.serving_size,
                           **{'base_' + key: getattr(food, key) for key in MACROS})
    compute(entry)
    db.add(entry); db.commit(); db.refresh(entry)
    return serialized(entry)


@router.post('/entries/quick', response_model=EntryOut, status_code=201)
def create_quick(body: object = Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    day, meal_id = common(body, member, quick=True)
    meal_or_404(db, member, meal_id)
    entry = NutritionEntry(member_id=member.id, meal_id=meal_id, date=day, source='manual_quick',
                           name=(body.get('label') or 'Entrada rápida').strip(),
                           **{key: number(body[key], positive=key == 'kcal') if body.get(key) is not None else None for key in MACROS})
    db.add(entry); db.commit(); db.refresh(entry)
    return serialized(entry)


@router.post('/entries/recipe', response_model=EntryOut, status_code=201)
def create_recipe_entry(body: object = Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    if not isinstance(body, dict):
        raise ApiError(422, 'invalid_request')
    fields = ['date', 'meal_id', 'recipe_id', 'servings']
    bad = [field for field in fields if field not in body]
    day = strict_date(body.get('date'))
    meal_id = identifier(body.get('meal_id'))
    recipe_id = identifier(body.get('recipe_id'))
    if 'date' in body and day is None: bad.append('date')
    if 'meal_id' in body and meal_id is None: bad.append('meal_id')
    if 'recipe_id' in body and recipe_id is None: bad.append('recipe_id')
    if bad:
        raise ApiError(422, 'invalid_entry', fields=bad)
    if day > today(member):
        raise ApiError(422, 'future_date')
    meal_or_404(db, member, meal_id)
    recipe = db.scalar(select(NutritionRecipe).where(
        NutritionRecipe.id == recipe_id, NutritionRecipe.member_id == member.id))
    if recipe is None:
        raise ApiError(404, 'not_found')
    servings = number(body['servings'], positive=True)
    if servings is None:
        raise ApiError(422, 'invalid_quantity')
    _, _, per_serving = recipe_values(recipe_items(db, recipe), recipe.servings)
    entry = NutritionEntry(member_id=member.id, meal_id=meal_id, recipe_id=recipe.id,
                           date=day, source='manual', name=recipe.name, unit='serving',
                           quantity=servings, serving_size=100,
                           **{'base_' + key: per_serving[key] for key in MACROS})
    compute(entry)
    db.add(entry); db.commit(); db.refresh(entry)
    return serialized(entry)


@router.patch('/entries/{id}', response_model=EntryOut)
def update_entry(id: str, body: object = Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    entry = entry_or_404(db, member, id)
    if entry.date > today(member): raise ApiError(422, 'future_date')
    if not isinstance(body, dict): raise ApiError(422, 'invalid_request')
    values = {key: body[key] for key in ('quantity', 'meal_id') if key in body}
    if not values: raise ApiError(422, 'invalid_entry', fields=[])
    if 'meal_id' in values:
        key = identifier(values['meal_id'])
        if key is None: raise ApiError(422, 'invalid_entry', fields=['meal_id'])
        meal_or_404(db, member, key)
        entry.meal_id = key
    if 'quantity' in values:
        quantity = number(values['quantity'], positive=True)
        if entry.source == 'manual_quick' or quantity is None: raise ApiError(422, 'invalid_quantity')
        entry.quantity = quantity
        compute(entry)
    db.commit(); db.refresh(entry)
    return serialized(entry)


@router.delete('/entries/{id}', status_code=204)
def delete_entry(id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    entry = entry_or_404(db, member, id)
    if entry.date > today(member): raise ApiError(422, 'future_date')
    db.delete(entry)
    db.commit()
    return Response(status_code=204)
