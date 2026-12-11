from uuid import UUID
from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session
from app.auth.deps import current_member
from app.db import get_db
from app.security.csrf import csrf_dependency
from app.routines import service
from app.routines.schemas import RoutineInput, RoutineResponse, RoutineListItem, RoutineFromSessionInput

router = APIRouter(prefix='/api', tags=['routines'], dependencies=[Depends(csrf_dependency)])


@router.get('/routines', response_model=list[RoutineListItem])
def routines(archived: bool = False, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.list_routines(db, member, archived)


@router.post('/routines', response_model=RoutineResponse, status_code=201)
def create(data: RoutineInput, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.save(db, member, data)


@router.get('/routines/{routine_id}', response_model=RoutineResponse)
def read(routine_id: UUID, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.detail(db, service.owned(db, member, routine_id))


@router.put('/routines/{routine_id}', response_model=RoutineResponse,
            responses={404: {'description': 'Routine not found'}, 409: {'description': 'Routine archived'}})
def replace(routine_id: UUID, data: RoutineInput, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.save(db, member, data, service.editable(db, member, routine_id))


@router.post('/routines/{routine_id}/duplicate', response_model=RoutineResponse, status_code=201,
             responses={404: {'description': 'Routine not found'}})
def duplicate(routine_id: UUID, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.duplicate(db, member, service.owned(db, member, routine_id))


@router.post('/routines/{routine_id}/archive', response_model=RoutineResponse,
             responses={404: {'description': 'Routine not found'}})
def archive(routine_id: UUID, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.archive(db, service.owned(db, member, routine_id))


@router.post('/routines/{routine_id}/restore', response_model=RoutineResponse,
             responses={404: {'description': 'Routine not found'}})
def restore(routine_id: UUID, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.restore(db, service.owned(db, member, routine_id))


@router.delete('/routines/{routine_id}', status_code=204,
               responses={204: {'description': 'Routine deleted'}, 404: {'description': 'Routine not found'}})
def delete(routine_id: UUID, member=Depends(current_member), db: Session = Depends(get_db)):
    service.delete_routine(db, service.owned(db, member, routine_id))
    return Response(status_code=204)


@router.post('/sessions/{session_id}/routine', response_model=RoutineResponse, status_code=201,
             responses={404: {'description': 'Session not found'}, 422: {'description': 'Invalid name'}})
def from_session(session_id: UUID, data: RoutineFromSessionInput | None = None,
                 member=Depends(current_member), db: Session = Depends(get_db)):
    return service.from_session(db, member, session_id, data.name if data else None)
