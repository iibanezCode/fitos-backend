# FitOS backend

FastAPI service for FitOS. The initial API exposes `GET /api/health`, Swagger
at `/api/docs`, and the OpenAPI document at `/api/openapi.json`.

The integrated stack and its runbook live in the sibling `fitos-infra` checkout.
For backend-only development with Python 3.13:

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest
python -m uvicorn app.main:app --reload
```
