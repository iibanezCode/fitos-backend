from datetime import date, datetime
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field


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


class Measurement(BaseModel):
    id: UUID
    date: date
    weight_kg: float
    waist_cm: float | None
    note: str | None


class MeasurementList(BaseModel):
    items: list[Measurement]


class LatestMeasurement(BaseModel):
    date: date
    weight_kg: float
    waist_cm: float | None


class TrendPoint(BaseModel):
    date: date
    weight_kg: float


class BodyProgress(BaseModel):
    from_: date = Field(alias='from')
    to: date
    count: int
    latest: LatestMeasurement | None
    change_kg: float | None
    trend: list[TrendPoint] | None
    trend_window_days: int | None
    waist_chart: bool
    delta_14d_kg: float | None
    model_config = ConfigDict(populate_by_name=True)


class PendingTarget(BaseModel):
    sessions_per_week: int
    effective_from: date


class Target(BaseModel):
    sessions_per_week: int
    next: PendingTarget | None


class Streak(BaseModel):
    current_weeks: int
    best_weeks: int


class TrainingProgress(BaseModel):
    week_start: date
    week_end: date
    sessions: int
    volume_kg: float
    active_days: int
    target: Target
    streak: Streak
