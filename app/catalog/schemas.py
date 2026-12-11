from datetime import datetime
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


class LibraryResponse(BaseModel):
    items: list[ExerciseFull]


class ExerciseDeleteResponse(BaseModel):
    outcome: str
    exercise: ExerciseFull | None
