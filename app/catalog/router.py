from fastapi import APIRouter, Body, Depends
from sqlalchemy.orm import Session
from app.auth.deps import current_member
from app.catalog import service
from app.db import get_db
from app.security.csrf import csrf_dependency
from app.catalog.schemas import ExerciseDeleteResponse, ExerciseDetail, ExerciseFull, ExerciseResponse, LibraryResponse

router = APIRouter(prefix='/api', tags=['catalog'], dependencies=[Depends(csrf_dependency)])


@router.get('/exercises', response_model=list[ExerciseResponse],
            responses={422: {'description': 'Invalid kind'}})
def exercises(q: str = '', kind: str = 'strength', member=Depends(current_member), db: Session = Depends(get_db)):
    return service.picker(db, member, q, kind)


@router.get('/exercises/library', response_model=LibraryResponse,
            responses={422: {'description': 'Invalid source, archived or kind value'}})
def library(q: str = '', source: str = 'all', archived: str | None = None, kind: str = 'all',
            member=Depends(current_member), db: Session = Depends(get_db)):
    return service.library(db, member, q, source, archived, kind)


@router.post('/exercises', response_model=ExerciseFull, status_code=201,
             responses={409: {'description': 'Duplicate name'}, 422: {'description': 'Invalid exercise'}})
def create(data: dict = Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    return service.create(db, member, data)


@router.get('/exercises/{exercise_id}', response_model=ExerciseDetail,
            responses={404: {'description': 'Exercise not found'}})
def read(exercise_id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.read(db, member, exercise_id)


@router.put('/exercises/{exercise_id}', response_model=ExerciseFull,
            responses={404: {'description': 'Exercise not found'},
                       409: {'description': 'Catalog exercise, archived exercise or duplicate name'},
                       422: {'description': 'Invalid exercise'}})
def replace(exercise_id: str, data: dict = Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    return service.update(db, member, exercise_id, data)


@router.delete('/exercises/{exercise_id}', response_model=ExerciseDeleteResponse,
               responses={404: {'description': 'Exercise not found'}, 409: {'description': 'Catalog exercise'}})
def delete(exercise_id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.delete(db, member, exercise_id)


@router.post('/exercises/{exercise_id}/restore', response_model=ExerciseFull,
             responses={404: {'description': 'Exercise not found'}, 409: {'description': 'Catalog exercise'}})
def restore(exercise_id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.restore(db, member, exercise_id)
