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
