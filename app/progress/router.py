from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.auth.deps import current_member
from app.db import get_db
from app.progress import service
from app.progress.schemas import TodaySession, WeekProgress
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api', tags=['progress'], dependencies=[Depends(csrf_dependency)])


@router.get('/progress/week', response_model=WeekProgress)
def week(member=Depends(current_member), db: Session = Depends(get_db)):
    return service.week_progress(db, member)


@router.get('/sessions/today', response_model=list[TodaySession])
def today(member=Depends(current_member), db: Session = Depends(get_db)):
    return service.todays_sessions(db, member)
