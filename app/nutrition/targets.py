from datetime import timedelta

from fastapi import APIRouter, Body, Depends
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.deps import current_member
from app.db import get_db
from app.errors import ApiError
from app.models import NutritionTarget
from app.nutrition.calc import coherent, number, today
from app.nutrition.schemas import TargetOut
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api/nutrition', tags=['nutrition'], dependencies=[Depends(csrf_dependency)])
FIELDS = ('kcal', 'protein', 'carbs', 'fat', 'fiber')


def active_target(db, member, on):
    return db.scalar(select(NutritionTarget).where(
        NutritionTarget.member_id == member.id,
        NutritionTarget.effective_from <= on,
        (NutritionTarget.effective_to.is_(None) | (NutritionTarget.effective_to >= on)),
    ).order_by(NutritionTarget.effective_from.desc()).limit(1))


def serialize(row):
    return {'id': row.id, **{key: getattr(row, key) for key in FIELDS},
            'source': row.source, 'effective_from': row.effective_from,
            'effective_to': row.effective_to,
            'coherence_warning': not coherent(row.kcal, row.protein, row.carbs, row.fat)}


def validated(body):
    if not isinstance(body, dict):
        raise ApiError(422, 'invalid_target', fields=[])
    values = {key: number(body.get(key), positive=key == 'kcal') for key in FIELDS[:4]}
    fiber = body.get('fiber')
    values['fiber'] = None if fiber is None else number(fiber)
    bad = [key for key in FIELDS if (key != 'fiber' or fiber is not None) and values[key] is None]
    if bad:
        raise ApiError(422, 'invalid_target', fields=bad)
    return values


@router.get('/target', response_model=dict[str, TargetOut | None])
def get_target(member=Depends(current_member), db: Session = Depends(get_db)):
    row = active_target(db, member, today(member))
    return {'target': serialize(row) if row else None}


@router.put('/target', response_model=dict[str, TargetOut])
def put_target(body: object = Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    values = validated(body)
    for attempt in range(2):
        current = today(member)
        db.execute(delete(NutritionTarget).where(NutritionTarget.member_id == member.id,
                                                 NutritionTarget.effective_from > current))
        row = db.scalar(select(NutritionTarget).where(NutritionTarget.member_id == member.id,
                                                     NutritionTarget.effective_from == current))
        if row is None:
            previous = active_target(db, member, current)
            if previous is not None:
                previous.effective_to = current - timedelta(days=1)
            row = NutritionTarget(member_id=member.id, effective_from=current, source='self', **values)
            db.add(row)
        else:
            for key, value in values.items():
                setattr(row, key, value)
            row.effective_to = None
        try:
            db.commit()
            db.refresh(row)
            return {'target': serialize(row)}
        except IntegrityError:
            db.rollback()
            if attempt:
                raise


@router.get('/targets', response_model=list[TargetOut])
def list_targets(member=Depends(current_member), db: Session = Depends(get_db)):
    rows = db.scalars(select(NutritionTarget).where(NutritionTarget.member_id == member.id)
                      .order_by(NutritionTarget.effective_from.desc())).all()
    return [serialize(row) for row in rows]
