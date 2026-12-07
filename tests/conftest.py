from contextlib import ExitStack
from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app import clock
from app.db import get_db
from app.main import app
from app.models import Base

@pytest.fixture
def fake_clock(monkeypatch):
    class Clock:
        value = datetime(2026, 1, 1, tzinfo=timezone.utc)
        def now(self): return self.value
        def advance(self, delta): self.value += delta
    result = Clock()
    monkeypatch.setattr(clock, 'now', result.now)
    return result

@pytest.fixture
def engine():
    result = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(result)
    yield result
    result.dispose()

@pytest.fixture
def client_factory(engine, fake_clock):
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    def override():
        with factory() as db: yield db
    app.dependency_overrides[get_db] = override
    try:
        with ExitStack() as stack:
            def create(**kwargs):
                return stack.enter_context(TestClient(app, headers={'Origin': 'http://localhost:8080'}, **kwargs))
            yield create
    finally:
        app.dependency_overrides.pop(get_db, None)

@pytest.fixture
def client(client_factory):
    return client_factory()

@pytest.fixture(autouse=True)
def reset_throttles():
    from app.security.throttle import reset
    reset()
    yield
    reset()

@pytest.fixture
def outbox():
    from app.mail import Outbox, get_mailer
    result = Outbox()
    app.dependency_overrides[get_mailer] = lambda: result
    yield result
    app.dependency_overrides.pop(get_mailer, None)


@pytest.fixture
def seeded(engine):
    from sqlalchemy.orm import Session
    from app.catalog.seed import load
    with Session(engine) as db:
        load(db)
        db.commit()
