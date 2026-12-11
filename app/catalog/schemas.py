from datetime import date as Date, datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict


class ExerciseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    slug: str | None
    name: str
    custom: bool


class ExerciseFull(ExerciseResponse):
    kind: str
    archived: bool
    muscle_group: str | None
    equipment: str | None
    last_performed_at: datetime | None


class SummarySet(BaseModel):
    weight_kg: float
    reps: int


class SummaryLast(BaseModel):
    performed_at: datetime
    sets: list[SummarySet]


class SummaryBest(BaseModel):
    weight_kg: float
    reps: int
    date: Date
    session_id: UUID


class HistorySummary(BaseModel):
    sessions: int
    sets: int
    last: SummaryLast | None
    best: SummaryBest | None


class ExerciseDetail(ExerciseFull):
    used: bool
    routines: int
    summary: HistorySummary


class LibraryResponse(BaseModel):
    items: list[ExerciseFull]


class ExerciseDeleteResponse(BaseModel):
    outcome: str
    exercise: ExerciseFull | None
