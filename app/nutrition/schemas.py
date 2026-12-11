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
    brand: str | None = None
    barcode: str | None = None


class MealOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    position: int


class EntryOut(BaseModel):
    id: UUID
    recipe_id: UUID | None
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


class TargetOut(BaseModel):
    id: UUID
    kcal: float
    protein: float
    carbs: float
    fat: float
    fiber: float | None
    source: str
    effective_from: date
    effective_to: date | None
    coherence_warning: bool


class RemainingOut(BaseModel):
    kcal: float
    protein: float
    carbs: float
    fat: float
    fiber: float | None


class DayOut(BaseModel):
    date: date
    readonly: bool
    meals: list[DayMealOut]
    totals: DayTotalsOut | None
    target: TargetOut | None
    remaining: RemainingOut | None


class RecipeNutrients(BaseModel):
    kcal: float
    protein: float
    carbs: float
    fat: float
    fiber: float | None
    fiber_partial: bool


class RecipeIngredientOut(BaseModel):
    food_id: UUID
    name: str
    quantity: float
    unit: str
    nutrients: RecipeNutrients


class RecipeListOut(BaseModel):
    id: UUID
    name: str
    servings: float
    ingredient_count: int
    per_serving: RecipeNutrients


class RecipeDetailOut(BaseModel):
    id: UUID
    name: str
    servings: float
    ingredients: list[RecipeIngredientOut]
    batch: RecipeNutrients
    per_serving: RecipeNutrients
