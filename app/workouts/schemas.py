from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID
from app.history.schemas import HistorySession
from pydantic import BaseModel, Field, field_validator


class StartDraft(BaseModel):
    routine_id: UUID | None = None
    name: str | None = None


class SetInput(BaseModel):
    weight_kg: Decimal | None = Field(ge=0, le=Decimal('99999.99'), allow_inf_nan=False)
    reps: int | None = Field(strict=True, ge=0, le=1000)
    completed: bool = Field(strict=True)

    @field_validator('weight_kg')
    @classmethod
    def round_load(cls, value):
        return value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) if value is not None else None


class ExerciseInput(BaseModel):
    exercise_id: UUID
    notes: str | None = Field(default=None, max_length=500)
    sets: list[SetInput] = Field(max_length=40)


class SaveDraft(BaseModel):
    base_version: int = Field(strict=True, ge=1)
    name: str | None = None
    exercises: list[ExerciseInput] = Field(max_length=40)


class SetResponse(BaseModel):
    weight_kg: float | None
    reps: int | None
    target_reps: int | None
    completed: bool


class DraftExerciseResponse(BaseModel):
    exercise_id: UUID
    slug: str | None
    name: str
    custom: bool
    archived: bool
    notes: str | None
    sets: list[SetResponse]


class DraftResponse(BaseModel):
    id: UUID
    routine_id: UUID | None
    routine_name: str
    free: bool
    started_at: datetime
    version: int
    exercises: list[DraftExerciseResponse]


class DraftEnvelope(BaseModel):
    draft: DraftResponse


class FinishRequest(BaseModel):
    base_version: int = Field(strict=True, ge=1)


class FinishedSetResponse(BaseModel):
    weight_kg: float
    reps: int


class FinishedExerciseResponse(BaseModel):
    exercise_id: UUID
    slug: str | None
    name: str
    custom: bool
    archived: bool
    notes: str | None
    sets: list[FinishedSetResponse]


class FinishedSessionResponse(BaseModel):
    id: UUID
    routine_id: UUID | None
    routine_name: str
    started_at: datetime
    finished_at: datetime
    exercises: list[FinishedExerciseResponse]


class NewRecord(BaseModel):
    exercise_id: UUID
    name: str
    weight_kg: float
    reps: int


class SummaryResponse(BaseModel):
    duration_s: int
    sets: int
    volume_kg: float
    new_records: list[NewRecord]


class FinishEnvelope(BaseModel):
    session: FinishedSessionResponse
    summary: SummaryResponse


class LastTimeResponse(BaseModel):
    sets: list[FinishedSetResponse]
    performed_at: datetime


class CardioSummary(BaseModel):
    kind: str
    duration_s: int
    distance_km: float | None
    entries: int
    pace_s_per_km: int | None


class CardioEnvelope(BaseModel):
    session: HistorySession
    summary: CardioSummary
