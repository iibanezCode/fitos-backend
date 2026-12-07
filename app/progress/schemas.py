from datetime import date, datetime
from uuid import UUID
from pydantic import BaseModel


class WeekProgress(BaseModel):
    week_start: date
    week_end: date
    sessions: int
    volume_kg: float


class TodaySession(BaseModel):
    id: UUID
    started_at: datetime
    routine_name: str
    duration_s: int
