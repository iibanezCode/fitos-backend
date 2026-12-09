from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import current_member
from app.db import get_db
from app.errors import ApiError
from app.models import NutritionEntry
from app.nutrition.calc import MACROS, serialized, strict_date, today
from app.nutrition.meals import ensure_defaults
from app.nutrition.schemas import DayOut
from app.nutrition.targets import active_target, serialize
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api/nutrition', tags=['nutrition'], dependencies=[Depends(csrf_dependency)])


@router.get('/day', response_model=DayOut)
def get_day(date: str | None = None, member=Depends(current_member), db: Session = Depends(get_db)):
    current = today(member)
    chosen = current if date is None else strict_date(date)
    if chosen is None: raise ApiError(422, 'invalid_date')
    labels = ensure_defaults(db, member)
    entries = db.scalars(select(NutritionEntry).where(NutritionEntry.member_id == member.id, NutritionEntry.date == chosen)
                         .order_by(NutritionEntry.created_at, NutritionEntry.id)).all()
    groups = [{'meal_id': label.id, 'name': label.name,
               'entries': [serialized(entry) for entry in entries if entry.meal_id == label.id]} for label in labels]
    totals = None
    if entries:
        totals = {key: sum((getattr(row, key) for row in entries if getattr(row, key) is not None), Decimal(0)) for key in MACROS}
        has_fiber = any(row.fiber is not None for row in entries)
        totals['fiber'] = totals['fiber'] if has_fiber else None
        totals['fiber_partial'] = has_fiber and any(row.fiber is None for row in entries)
    target = active_target(db, member, min(chosen, current))
    remaining = None
    if target is not None:
        remaining = {key: getattr(target, key) - (totals[key] if totals else Decimal(0))
                     for key in ('kcal', 'protein', 'carbs', 'fat')}
        remaining['fiber'] = (target.fiber - totals['fiber'] if target.fiber is not None and
                              totals is not None and totals['fiber'] is not None else None)
    return {'date': chosen, 'readonly': chosen > current, 'meals': groups, 'totals': totals,
            'target': serialize(target) if target else None, 'remaining': remaining}
