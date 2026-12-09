"""Request and response schemas for the assistant routes."""
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field


class MessageIn(BaseModel):
    text: str


class FactOut(BaseModel):
    label: str
    value: float
    unit: str | None = None


class WorkoutSourceOut(BaseModel):
    kind: Literal['workout']
    id: str


class NutritionDaySourceOut(BaseModel):
    kind: Literal['nutrition_day']
    date: str


SourceOut = Annotated[Union[WorkoutSourceOut, NutritionDaySourceOut],
                      Field(discriminator='kind')]


class RangeOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    start: str = Field(alias='from')
    end: str = Field(alias='to')


class ActionOut(BaseModel):
    id: str
    type: str
    status: Literal['pending', 'accepted', 'discarded']
    payload: dict


class AcceptedIn(BaseModel):
    resource_id: str


class MessageOut(BaseModel):
    id: str
    role: Literal['user', 'assistant']
    text: str
    range: RangeOut | None
    facts: list[FactOut]
    sources: list[SourceOut]
    refusal: Literal['medical'] | None
    action: ActionOut | None


class ConversationOut(BaseModel):
    id: str
    messages: list[MessageOut]


class SummaryOut(BaseModel):
    id: str
    title: str
    last_message_at: str


class CreatedOut(BaseModel):
    id: str


class DegradedOut(BaseModel):
    code: str
    message: str


class TurnOk(BaseModel):
    message: MessageOut


class TurnDegraded(BaseModel):
    degraded: DegradedOut
