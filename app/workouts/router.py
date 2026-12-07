from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session
from app.auth.deps import current_member
from app.db import get_db
from app.security.csrf import csrf_dependency
from app.workouts import service
from app.workouts.schemas import DraftEnvelope, StartDraft, SaveDraft

router = APIRouter(prefix='/api', tags=['workouts'], dependencies=[Depends(csrf_dependency)])


@router.get('/sessions/draft', response_model=DraftEnvelope, responses={204: {'description': 'No draft'}})
def read(member=Depends(current_member), db: Session = Depends(get_db)):
    draft = service.current_draft(db, member)
    if draft is None:
        return Response(status_code=204)
    return {'draft': service.detail(db, draft)}


@router.post('/sessions/draft', response_model=DraftEnvelope, status_code=201,
             responses={404: {'description': 'Routine not found'}, 409: {'description': 'Draft exists'}})
def start(data: StartDraft, member=Depends(current_member), db: Session = Depends(get_db)):
    return {'draft': service.start(db, member, data.routine_id)}


@router.put('/sessions/draft', response_model=DraftEnvelope,
            responses={404: {'description': 'Draft not found'}, 409: {'description': 'Version conflict'}})
def save(data: SaveDraft, member=Depends(current_member), db: Session = Depends(get_db)):
    return {'draft': service.save(db, member, data)}


@router.delete('/sessions/draft', status_code=204, responses={204: {'description': 'Draft discarded'}})
def discard(member=Depends(current_member), db: Session = Depends(get_db)):
    service.discard(db, member)
    return Response(status_code=204)
