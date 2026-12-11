from datetime import datetime
from uuid import UUID
from pydantic import BaseModel


class HistoryItem(BaseModel):
    id: UUID
    started_at: datetime
    routine_name: str
    free: bool
    duration_s: int
    sets: int
    volume_kg: float


class HistoryPage(BaseModel):
    items: list[HistoryItem]
    next_cursor: str | None


class HistorySet(BaseModel):
    weight_kg: float
    reps: int


class HistoryExercise(BaseModel):
    exercise_id: UUID
    slug: str | None
    name: str
    custom: bool
    archived: bool
    notes: str | None
    volume_kg: float
    sets: list[HistorySet]


class HistorySession(BaseModel):
    id: UUID
    routine_id: UUID | None
    routine_name: str
    free: bool
    started_at: datetime
    finished_at: datetime
    duration_s: int
    sets: int
    volume_kg: float
    exercises: list[HistoryExercise]


class SessionEnvelope(BaseModel):
    session: HistorySession
