from uuid import UUID

from fastapi import APIRouter, Body, Depends, Response
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.deps import current_member
from app.db import get_db
from app.errors import ApiError
from app.models import NutritionEntry, NutritionFood, NutritionRecipe, NutritionRecipeIngredient
from app.nutrition.calc import number, recipe_values
from app.nutrition.schemas import RecipeDetailOut, RecipeListOut
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api/nutrition/recipes', tags=['nutrition'],
                   dependencies=[Depends(csrf_dependency)])


def recipe_or_404(db, member, identifier):
    try:
        recipe_id = UUID(identifier)
    except ValueError:
        raise ApiError(404, 'not_found')
    recipe = db.scalar(select(NutritionRecipe).where(
        NutritionRecipe.id == recipe_id, NutritionRecipe.member_id == member.id))
    if recipe is None:
        raise ApiError(404, 'not_found')
    return recipe


def _name(db, member, value, own=None):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 120:
        raise ApiError(422, 'name_required', fields=['name'])
    name = value.strip()
    existing = db.scalar(select(NutritionRecipe.id).where(
        NutritionRecipe.member_id == member.id,
        func.lower(NutritionRecipe.name) == name.lower()))
    if existing is not None and existing != own:
        raise ApiError(422, 'name_taken', fields=['name'])
    return name


def _servings(value):
    parsed = number(value, positive=True)
    if parsed is None or parsed > 100:
        raise ApiError(422, 'invalid_servings', fields=['servings'])
    return parsed


def _ingredients(db, member, value):
    if not isinstance(value, list) or not 1 <= len(value) <= 30:
        raise ApiError(422, 'invalid_ingredients', fields=['ingredients'])
    rows = []
    seen = set()
    for item in value:
        if not isinstance(item, dict):
            raise ApiError(422, 'invalid_ingredients', fields=['ingredients'])
        try:
            food_id = UUID(item['food_id'])
        except (KeyError, TypeError, ValueError, AttributeError):
            raise ApiError(422, 'invalid_ingredients', fields=['ingredients'])
        food = db.scalar(select(NutritionFood).where(
            NutritionFood.id == food_id, NutritionFood.member_id == member.id))
        if food is None:
            raise ApiError(404, 'not_found')
        quantity = number(item.get('quantity'), positive=True)
        unit = item.get('unit')
        if (food.source != 'manual' or food_id in seen or quantity is None or
                unit not in (food.basis, 'serving') or
                (unit == 'serving' and food.serving_size is None)):
            raise ApiError(422, 'invalid_ingredients', fields=['ingredients'])
        seen.add(food_id)
        rows.append((food_id, quantity, unit))
    return rows


def recipe_items(db, recipe):
    return db.execute(select(NutritionRecipeIngredient, NutritionFood)
                      .join(NutritionFood, NutritionFood.id == NutritionRecipeIngredient.food_id)
                      .where(NutritionRecipeIngredient.recipe_id == recipe.id)
                      .order_by(NutritionRecipeIngredient.position)).all()


def _detail(db, recipe):
    ingredients, batch, per_serving = recipe_values(recipe_items(db, recipe), recipe.servings)
    return {'id': recipe.id, 'name': recipe.name, 'servings': recipe.servings,
            'ingredients': ingredients, 'batch': batch, 'per_serving': per_serving}


def _insert_ingredients(db, recipe, rows):
    for position, (food_id, quantity, unit) in enumerate(rows):
        db.add(NutritionRecipeIngredient(recipe_id=recipe.id, food_id=food_id,
                                         position=position, quantity=quantity, unit=unit))


def _commit(db):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(422, 'name_taken', fields=['name'])


@router.get('', response_model=list[RecipeListOut])
def list_recipes(member=Depends(current_member), db: Session = Depends(get_db)):
    recipes = db.scalars(select(NutritionRecipe).where(NutritionRecipe.member_id == member.id)
                         .order_by(func.lower(NutritionRecipe.name), NutritionRecipe.id)).all()
    result = []
    for recipe in recipes:
        ingredients, _, per_serving = recipe_values(recipe_items(db, recipe), recipe.servings)
        result.append({'id': recipe.id, 'name': recipe.name, 'servings': recipe.servings,
                       'ingredient_count': len(ingredients), 'per_serving': per_serving})
    return result


@router.post('', response_model=RecipeDetailOut, status_code=201)
def create_recipe(body: object = Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    if not isinstance(body, dict):
        raise ApiError(422, 'invalid_request')
    name = _name(db, member, body.get('name'))
    servings = _servings(body.get('servings'))
    rows = _ingredients(db, member, body.get('ingredients'))
    recipe = NutritionRecipe(member_id=member.id, name=name, servings=servings)
    db.add(recipe)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ApiError(422, 'name_taken', fields=['name'])
    _insert_ingredients(db, recipe, rows)
    _commit(db)
    return _detail(db, recipe)


@router.get('/{id}', response_model=RecipeDetailOut)
def get_recipe(id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    return _detail(db, recipe_or_404(db, member, id))


@router.patch('/{id}', response_model=RecipeDetailOut)
def update_recipe(id: str, body: object = Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    recipe = recipe_or_404(db, member, id)
    if not isinstance(body, dict):
        raise ApiError(422, 'invalid_request')
    if 'name' not in body and 'servings' not in body and 'ingredients' not in body:
        raise ApiError(422, 'invalid_request')
    name = _name(db, member, body['name'], recipe.id) if 'name' in body else recipe.name
    servings = _servings(body['servings']) if 'servings' in body else recipe.servings
    rows = _ingredients(db, member, body['ingredients']) if 'ingredients' in body else None
    recipe.name = name
    recipe.servings = servings
    if rows is not None:
        db.execute(delete(NutritionRecipeIngredient).where(NutritionRecipeIngredient.recipe_id == recipe.id))
        _insert_ingredients(db, recipe, rows)
    _commit(db)
    return _detail(db, recipe)


@router.post('/{id}/duplicate', response_model=RecipeDetailOut, status_code=201)
def duplicate_recipe(id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    source = recipe_or_404(db, member, id)
    rows = [(item.food_id, item.quantity, item.unit) for item, _ in recipe_items(db, source)]
    for suffix in range(1, 1001):
        name = f'{source.name} (copia)' if suffix == 1 else f'{source.name} (copia {suffix})'
        if len(name) > 120:
            raise ApiError(422, 'name_taken', fields=['name'])
        if db.scalar(select(NutritionRecipe.id).where(NutritionRecipe.member_id == member.id,
                                                    func.lower(NutritionRecipe.name) == name.lower())):
            continue
        try:
            with db.begin_nested():
                copy = NutritionRecipe(member_id=member.id, name=name, servings=source.servings)
                db.add(copy)
                db.flush()
                _insert_ingredients(db, copy, rows)
                db.flush()
        except IntegrityError:
            continue
        db.commit()
        return _detail(db, copy)
    raise ApiError(422, 'name_taken', fields=['name'])


@router.delete('/{id}', status_code=204)
def delete_recipe(id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    recipe = recipe_or_404(db, member, id)
    db.execute(update(NutritionEntry).where(NutritionEntry.member_id == member.id,
                                            NutritionEntry.recipe_id == recipe.id).values(recipe_id=None))
    db.execute(delete(NutritionRecipeIngredient).where(NutritionRecipeIngredient.recipe_id == recipe.id))
    db.delete(recipe)
    db.commit()
    return Response(status_code=204)
