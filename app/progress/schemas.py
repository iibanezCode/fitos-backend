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
    kind: str
    duration_s: int
    distance_km: float | None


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


class Goal(BaseModel):
    weight_kg: float
    start_kg: float
    set_on: date


class BodyGoalSummary(Goal):
    remaining_kg: float | None
    progress: float | None
    reached: bool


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
    goal: BodyGoalSummary | None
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


class ExerciseRecord(BaseModel):
    exercise_id: UUID
    name: str
    weight_kg: float
    reps: int
    date: date


class BestSession(BaseModel):
    session_id: UUID
    routine_name: str
    volume_kg: float
    date: date


class RecordsResponse(BaseModel):
    exercises: list[ExerciseRecord]
    best_session: BestSession | None
    longest_streak_weeks: int


class ExerciseRef(BaseModel):
    exercise_id: UUID
    name: str


class ProgressPoint(BaseModel):
    session_id: UUID
    date: date
    top_weight_kg: float
    top_reps: int
    volume_kg: float


class ExerciseProgression(BaseModel):
    exercise_id: UUID
    name: str
    points: list[ProgressPoint]


class VolumeWeek(BaseModel):
    week_start: date
    sessions: int
    volume_kg: float


class VolumeResponse(BaseModel):
    weeks: list[VolumeWeek]


class CardioWeek(BaseModel):
    week_start: date
    sessions: int
    duration_s: int | None
    distance_km: float | None


class CardioProgress(BaseModel):
    weeks: list[CardioWeek]
    sessions: int
    duration_s: int | None
    distance_km: float | None
