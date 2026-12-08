from uuid import UUID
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
