from uuid import UUID
from datetime import date
from pydantic import BaseModel, ConfigDict


class FoodOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    basis: str
    kcal: float
    protein: float
    carbs: float
    fat: float
    fiber: float | None
    serving_size: float | None
    source: str


class MealOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    position: int


class EntryOut(BaseModel):
    id: UUID
    date: date
    meal_id: UUID
    name: str
    source: str
    quantity: float | None
    unit: str | None
    kcal: float
    protein: float
    carbs: float
    fat: float
    fiber: float | None
    coherence_warning: bool


class DayMealOut(BaseModel):
    meal_id: UUID
    name: str
    entries: list[EntryOut]


class DayTotalsOut(BaseModel):
    kcal: float
    protein: float
    carbs: float
    fat: float
    fiber: float | None
    fiber_partial: bool


class DayOut(BaseModel):
    date: date
    readonly: bool
    meals: list[DayMealOut]
    totals: DayTotalsOut | None
