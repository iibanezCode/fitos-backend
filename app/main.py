from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel


class HealthStatus(BaseModel):
    service: Literal["fitos-backend"] = "fitos-backend"
    status: Literal["ok"] = "ok"


app = FastAPI(
    title="FitOS API",
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
)


@app.get("/api/health", tags=["health"])
def health() -> HealthStatus:
    return HealthStatus()

from app.errors import install_handlers
from app.auth import router
install_handlers(app)
app.include_router(router)
from app.me import router as me_router
app.include_router(me_router)

from app.catalog.router import router as catalog_router
from app.routines.router import router as routines_router
app.include_router(catalog_router)
app.include_router(routines_router)

from app.workouts.router import router as workouts_router
app.include_router(workouts_router)

from app.progress.router import router as progress_router
app.include_router(progress_router)

from app.history.router import router as history_router
app.include_router(history_router)

from app.nutrition.foods import router as nutrition_foods_router
app.include_router(nutrition_foods_router)
from app.nutrition.meals import router as nutrition_meals_router
app.include_router(nutrition_meals_router)
from app.nutrition.entries import router as nutrition_entries_router
app.include_router(nutrition_entries_router)
from app.nutrition.day import router as nutrition_day_router
app.include_router(nutrition_day_router)
from app.nutrition.targets import router as nutrition_targets_router
app.include_router(nutrition_targets_router)
from app.nutrition.recipes import router as nutrition_recipes_router
app.include_router(nutrition_recipes_router)

from app.ai.router import router as ai_router, assistant as ai_assistant_router
app.include_router(ai_router)
app.include_router(ai_assistant_router)

from app.off.router import router as off_router
app.include_router(off_router)
from app.community.router import router as community_router
app.include_router(community_router)
from app.community.notifications_router import router as notifications_router
app.include_router(notifications_router)
from app.pro.collaboration import router as collaboration_router
from app.pro.professional import router as professional_router
app.include_router(collaboration_router)
app.include_router(professional_router)
