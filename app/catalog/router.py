from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.auth.deps import current_member
from app.db import get_db
from app.models import Exercise
from app.security.csrf import csrf_dependency
from app.catalog.schemas import ExerciseResponse

router = APIRouter(prefix='/api', tags=['catalog'], dependencies=[Depends(csrf_dependency)])


@router.get('/exercises', response_model=list[ExerciseResponse])
def exercises(q: str = '', member=Depends(current_member), db: Session = Depends(get_db)):
    query = q.strip().casefold()
    return [row for row in db.scalars(select(Exercise).order_by(Exercise.name))
            if query in row.name.casefold()]
