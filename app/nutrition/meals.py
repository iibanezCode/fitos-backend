from uuid import UUID

from fastapi import APIRouter, Body, Depends, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.deps import current_member
from app.db import get_db
from app.errors import ApiError
from app.models import NutritionMeal, NutritionEntry
from app.nutrition.schemas import MealOut
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api/nutrition', tags=['nutrition'], dependencies=[Depends(csrf_dependency)])
DEFAULTS = ('Desayuno', 'Comida', 'Cena', 'Snacks')


def ordered(db, member):
    return db.scalars(select(NutritionMeal).where(NutritionMeal.member_id == member.id).order_by(NutritionMeal.position)).all()


def ensure_defaults(db, member):
    labels = ordered(db, member)
    if labels:
        return labels
    try:
        for position, name in enumerate(DEFAULTS):
            db.add(NutritionMeal(member_id=member.id, name=name, position=position))
        db.commit()
    except IntegrityError:
        db.rollback()
    return ordered(db, member)


def name_value(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 60:
        raise ApiError(422, 'invalid_label', fields=['name'])
    return value.strip()


@router.get('/meals', response_model=list[MealOut])
def list_meals(member=Depends(current_member), db: Session = Depends(get_db)):
    return ensure_defaults(db, member)


@router.post('/meals', response_model=MealOut, status_code=201)
def create_meal(body: object = Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    if not isinstance(body, dict):
        raise ApiError(422, 'invalid_request')
    name = name_value(body.get('name'))
    for attempt in range(2):
        labels = ensure_defaults(db, member)
        if len(labels) >= 8:
            raise ApiError(422, 'max_labels')
        label = NutritionMeal(member_id=member.id, name=name, position=len(labels))
        db.add(label)
        try:
            db.commit()
            db.refresh(label)
            return label
        except IntegrityError:
            db.rollback()
            if attempt:
                if len(ensure_defaults(db, member)) >= 8:
                    raise ApiError(422, 'max_labels')
                raise ApiError(422, 'invalid_label', fields=['position'])


@router.patch('/meals/{id}', response_model=list[MealOut])
def update_meal(id: str, body: object = Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    labels = ensure_defaults(db, member)
    try:
        label_id = UUID(id)
    except ValueError:
        raise ApiError(404, 'not_found')
    if not any(row.id == label_id for row in labels):
        raise ApiError(404, 'not_found')
    if not isinstance(body, dict):
        raise ApiError(422, 'invalid_request')
    values = {key: value for key, value in body.items() if key in ('name', 'position')}
    if not values:
        raise ApiError(422, 'invalid_label', fields=[])
    bad = []
    if 'name' in values:
        try:
            values['name'] = name_value(values['name'])
        except ApiError:
            bad.append('name')
    if bad:
        raise ApiError(422, 'invalid_label', fields=bad)
    for attempt in range(2):
        labels = ensure_defaults(db, member)
        label = next((row for row in labels if row.id == label_id), None)
        if label is None:
            raise ApiError(404, 'not_found')
        if 'position' in values:
            position = values['position']
            if isinstance(position, bool) or not isinstance(position, int) or not 0 <= position < len(labels):
                raise ApiError(422, 'invalid_label', fields=['position'])
        try:
            if 'name' in values:
                label.name = values['name']
            if 'position' in values:
                labels.remove(label)
                labels.insert(values['position'], label)
                for index, row in enumerate(labels):
                    row.position = -index - 1
                db.flush()
                for index, row in enumerate(labels):
                    row.position = index
            db.commit()
            return ordered(db, member)
        except IntegrityError:
            db.rollback()
            if attempt:
                raise ApiError(422, 'invalid_label', fields=['position'])


@router.delete('/meals/{id}', status_code=204)
def delete_meal(id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    try:
        key = UUID(id)
    except ValueError:
        raise ApiError(404, 'not_found')
    labels = ensure_defaults(db, member)
    label = next((row for row in labels if row.id == key), None)
    if label is None: raise ApiError(404, 'not_found')
    if db.scalar(select(NutritionEntry.id).where(NutritionEntry.meal_id == key).limit(1)) is not None:
        raise ApiError(409, 'label_has_entries')
    try:
        db.delete(label)
        db.flush()
        labels.remove(label)
        for index, row in enumerate(labels): row.position = -index - 1
        db.flush()
        for index, row in enumerate(labels): row.position = index
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, 'label_has_entries')
    return Response(status_code=204)
