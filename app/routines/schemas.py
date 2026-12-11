from datetime import datetime
from typing import Any
from uuid import UUID
from pydantic import BaseModel, Field, field_validator


class RoutineExerciseInput(BaseModel):
    exercise_id: UUID
    target_sets: int | None = Field(default=None, strict=True, ge=1, le=20)
    target_reps: int | None = Field(default=None, strict=True, ge=1, le=100)
    # Cardio targets are validated by the service so that errors name the item, field and code.
    target_duration_s: Any = None
    target_distance_km: Any = None
    notes: str | None = Field(default=None, max_length=500)


class RoutineInput(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    kind: Any = None
    notes: str | None = Field(default=None, max_length=2000)
    exercises: list[RoutineExerciseInput] = Field(min_length=1, max_length=40)

    @field_validator('name')
    @classmethod
    def trim_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('name must not be blank')
        return value


class RoutineFromSessionInput(BaseModel):
    name: str | None = None


class RoutineExerciseResponse(BaseModel):
    exercise_id: UUID
    slug: str | None
    name: str
    custom: bool
    archived: bool
    target_sets: int | None
    target_reps: int | None
    target_duration_s: int | None
    target_distance_km: float | None
    notes: str | None


class RoutineResponse(BaseModel):
    id: UUID
    name: str
    kind: str
    notes: str | None
    archived: bool
    exercises: list[RoutineExerciseResponse]


class RoutineListItem(BaseModel):
    id: UUID
    name: str
    kind: str
    exercise_count: int
    last_performed_at: datetime | None
