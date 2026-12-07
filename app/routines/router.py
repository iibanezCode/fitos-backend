from uuid import UUID
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.auth.deps import current_member
from app.db import get_db
from app.security.csrf import csrf_dependency
from app.routines import service
from app.routines.schemas import RoutineInput, RoutineResponse, RoutineListItem

router = APIRouter(prefix='/api', tags=['routines'], dependencies=[Depends(csrf_dependency)])


@router.get('/routines', response_model=list[RoutineListItem])
def routines(member=Depends(current_member), db: Session = Depends(get_db)):
    return service.list_routines(db, member)


@router.post('/routines', response_model=RoutineResponse, status_code=201)
def create(data: RoutineInput, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.save(db, member, data)


@router.get('/routines/{routine_id}', response_model=RoutineResponse)
def read(routine_id: UUID, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.detail(db, service.owned(db, member, routine_id))


@router.put('/routines/{routine_id}', response_model=RoutineResponse)
def replace(routine_id: UUID, data: RoutineInput, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.save(db, member, data, service.owned(db, member, routine_id))
