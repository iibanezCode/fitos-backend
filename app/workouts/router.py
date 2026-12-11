from uuid import UUID
from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session
from app.auth.deps import current_member
from app.db import get_db
from app.security.csrf import csrf_dependency
from app.progress.measurements import raw_body
from app.workouts import service
from app.workouts.schemas import DraftEnvelope, StartDraft, SaveDraft, FinishRequest, FinishEnvelope, LastTimeResponse, CardioEnvelope, TimerRequest

router = APIRouter(prefix='/api', tags=['workouts'], dependencies=[Depends(csrf_dependency)])


@router.get('/sessions/draft', response_model=DraftEnvelope, responses={204: {'description': 'No draft'}})
def read(member=Depends(current_member), db: Session = Depends(get_db)):
    draft = service.current_draft(db, member)
    if draft is None:
        return Response(status_code=204)
    return {'draft': service.detail(db, draft)}


@router.post('/sessions/draft', response_model=DraftEnvelope, status_code=201,
             responses={404: {'description': 'Routine not found'},
                        409: {'description': 'Draft exists or routine archived'},
                        422: {'description': 'Invalid start or name'}})
def start(data: StartDraft | None = None, member=Depends(current_member), db: Session = Depends(get_db)):
    return {'draft': service.start(db, member, data or StartDraft())}


@router.put('/sessions/draft', response_model=DraftEnvelope,
            responses={404: {'description': 'Draft not found'}, 409: {'description': 'Version conflict'},
                       422: {'description': 'Unknown or archived exercise, invalid or fixed name'}})
def save(data: SaveDraft, member=Depends(current_member), db: Session = Depends(get_db)):
    return {'draft': service.save(db, member, data)}


@router.delete('/sessions/draft', status_code=204, responses={204: {'description': 'Draft discarded'}})
def discard(member=Depends(current_member), db: Session = Depends(get_db)):
    service.discard(db, member)
    return Response(status_code=204)


@router.post('/sessions/draft/timer', response_model=DraftEnvelope,
             responses={404: {'description': 'Draft not found'},
                        409: {'description': 'Version conflict or invalid timer action'},
                        422: {'description': 'Invalid entry index or draft kind mismatch'}})
def timer(data: TimerRequest, member=Depends(current_member), db: Session = Depends(get_db)):
    return {'draft': service.timer(db, member, data)}


@router.post('/sessions/draft/finish', response_model=FinishEnvelope | CardioEnvelope, status_code=201,
             responses={404: {'description': 'Draft not found'},
                        409: {'description': 'Version conflict'},
                        422: {'description': 'Invalid completed set, no entries or invalid entry'}})
def finish(data: FinishRequest, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.finish(db, member, data)


@router.post('/sessions/cardio', response_model=CardioEnvelope, status_code=201,
             responses={422: {'description': 'Invalid entry, name, start or exercise'}})
def log_cardio(raw=Depends(raw_body), member=Depends(current_member), db: Session = Depends(get_db)):
    return service.log_cardio(db, member, raw)


@router.get('/exercises/{exercise_id}/last-time', response_model=LastTimeResponse,
            responses={204: {'description': 'No finished session'}, 404: {'description': 'Unknown exercise'}})
def last_time(exercise_id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    result = service.last_time(db, member, exercise_id)
    return result if result is not None else Response(status_code=204)
