from datetime import datetime
from uuid import UUID
from pydantic import BaseModel


class HistoryItem(BaseModel):
    id: UUID
    started_at: datetime
    routine_name: str
    free: bool
    kind: str
    duration_s: int
    sets: int | None
    volume_kg: float | None
    distance_km: float | None
    pace_s_per_km: int | None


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


class HistoryEntry(BaseModel):
    exercise_id: UUID
    slug: str | None
    name: str
    custom: bool
    archived: bool
    duration_s: int | None
    distance_km: float | None
    avg_hr: int | None
    notes: str | None
    pace_s_per_km: int | None


class HistorySession(BaseModel):
    id: UUID
    routine_id: UUID | None
    routine_name: str
    free: bool
    started_at: datetime
    finished_at: datetime
    kind: str
    duration_s: int
    sets: int | None
    volume_kg: float | None
    distance_km: float | None
    pace_s_per_km: int | None
    exercises: list[HistoryExercise]
    entries: list[HistoryEntry]


class SessionEnvelope(BaseModel):
    session: HistorySession
