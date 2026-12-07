from uuid import UUID
from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session
from app.auth.deps import current_member
from app.db import get_db
from app.history import service
from app.history.schemas import HistoryPage, SessionEnvelope
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api', tags=['history'], dependencies=[Depends(csrf_dependency)])


@router.get('/sessions', response_model=HistoryPage)
def sessions(cursor: str | None = None, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.list_sessions(db, member, cursor)


@router.get('/sessions/{session_id}', response_model=SessionEnvelope,
            responses={404: {'description': 'Session not found'}})
def read(session_id: UUID, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.session_detail(db, member, session_id)


@router.delete('/sessions/{session_id}', status_code=204,
               responses={204: {'description': 'Session deleted'},
                          404: {'description': 'Session not found'}})
def remove(session_id: UUID, member=Depends(current_member), db: Session = Depends(get_db)):
    service.delete_session(db, member, session_id)
    return Response(status_code=204)
