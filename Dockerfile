FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY alembic.ini .
COPY alembic ./alembic

FROM base AS test-deps
COPY requirements-dev.txt .
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY contracts ./contracts
COPY contracts.lock .
COPY tests ./tests

FROM test-deps AS test
RUN python -m pytest -q

FROM base AS runtime
USER 10001
EXPOSE 8000
CMD ["sh", "-c", "python -m app.migrate && exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000"]
