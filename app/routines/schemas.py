from datetime import datetime
from uuid import UUID
from pydantic import BaseModel, Field, field_validator


class RoutineExerciseInput(BaseModel):
    exercise_id: UUID
    target_sets: int = Field(strict=True, ge=1, le=20)
    target_reps: int = Field(strict=True, ge=1, le=100)
    notes: str | None = Field(default=None, max_length=500)


class RoutineInput(BaseModel):
    name: str = Field(min_length=1, max_length=255)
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


class RoutineExerciseResponse(RoutineExerciseInput):
    slug: str | None
    name: str
    custom: bool
    archived: bool


class RoutineResponse(BaseModel):
    id: UUID
    name: str
    notes: str | None
    archived: bool
    exercises: list[RoutineExerciseResponse]


class RoutineListItem(BaseModel):
    id: UUID
    name: str
    exercise_count: int
    last_performed_at: datetime | None
