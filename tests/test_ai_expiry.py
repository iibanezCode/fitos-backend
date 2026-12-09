from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.ai import expire
from app.ai.conversations import append_turn
from app.models import AiAction, AiConversation, AiExpiryAudit, AiMessage, Member
from tests.test_auth_session import login
from tests.test_rtn import headers, member_client

URL = '/api/ai/conversations'


@pytest.fixture
def assistant(member_client, monkeypatch):
    monkeypatch.setenv('FITOS_AI_ASSISTANT_ENABLED', 'true')
    monkeypatch.setenv('FITOS_AI_PROVIDER', 'fake')
    return member_client


def renew(client, email='a@example.com'):
    assert login(client, email=email).status_code == 200
    return client


def start(client):
    result = client.post(URL, headers=headers(client))
    assert result.status_code == 201, result.text
    return result.json()['id']


def append(engine, conversation_id, text, answer='Respuesta'):
    with Session(engine) as db:
        conversation = db.get(AiConversation, UUID(conversation_id))
        append_turn(db, conversation, text, {
            'text': answer, 'range': None, 'facts': [], 'sources': [],
            'refusal': None,
            'action': {'type': 'log_meal', 'payload': {'date': '2026-01-01'}}})
        return conversation


def counts(engine):
    with Session(engine) as db:
        return (db.query(AiConversation).count(), db.query(AiMessage).count(),
                db.query(AiAction).count())


def audit(engine):
    with Session(engine) as db:
        return [(str(row.conversation_id), row.code) for row in
                db.scalars(select(AiExpiryAudit).order_by(AiExpiryAudit.expired_at,
                                                          AiExpiryAudit.id))]


def test_the_lazy_sweep_removes_expired_conversations(assistant, engine, fake_clock):
    old = start(assistant)
    append(engine, old, 'Antigua')
    fresh = start(assistant)
    append(engine, fresh, 'Reciente')
    empty = start(assistant)
    assert counts(engine) == (3, 4, 2)

    fake_clock.advance(timedelta(days=91))
    renew(assistant)
    append(engine, fresh, 'Sigue viva')
    fake_clock.advance(timedelta(days=91))
    renew(assistant)
    append(engine, fresh, 'Sigue viva de nuevo')

    listed = assistant.get(URL)
    assert listed.status_code == 200
    assert [row['id'] for row in listed.json()] == [fresh]
    with Session(engine) as db:
        assert db.get(AiConversation, UUID(old)) is None
        assert db.get(AiConversation, UUID(fresh)) is not None
        assert db.get(AiConversation, UUID(empty)) is not None
        assert db.query(AiMessage).filter(
            AiMessage.conversation_id == UUID(old)).count() == 0
        assert db.query(AiAction).filter(
            AiAction.conversation_id == UUID(old)).count() == 0
    assert audit(engine) == [(old, 'expired_after_90_days')]

    fake_clock.advance(timedelta(days=91))
    renew(assistant)
    created = assistant.post(URL, headers=headers(assistant))
    assert created.status_code == 201
    with Session(engine) as db:
        assert db.get(AiConversation, UUID(fresh)) is None
    assert [row[0] for row in audit(engine)] == [old, fresh]


def test_the_command_expires_conversations_of_all_members(assistant, engine,
                                                          client_factory, outbox,
                                                          fake_clock, monkeypatch):
    from tests.test_ses import other_member
    mine = start(assistant)
    append(engine, mine, 'Mia')
    other = other_member(client_factory, outbox)
    theirs = start(other)
    append(engine, theirs, 'Suya')

    fake_clock.advance(timedelta(days=91))

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(expire, 'SessionLocal', factory)
    assert expire.main() == 2
    assert {row[0] for row in audit(engine)} == {mine, theirs}
    assert counts(engine) == (0, 0, 0)

    assert expire.main() == 0
    assert len(audit(engine)) == 2


def test_each_expiry_leaves_a_content_free_audit_event(assistant, engine, fake_clock):
    conversation = start(assistant)
    append(engine, conversation, 'Texto privado de la conversacion',
           answer='Respuesta privada con 42 series')
    fake_clock.advance(timedelta(days=120))
    renew(assistant)
    assert assistant.post(URL, headers=headers(assistant)).status_code == 201

    with Session(engine) as db:
        rows = db.scalars(select(AiExpiryAudit)).all()
        assert len(rows) == 1
        row = rows[0]
        assert str(row.conversation_id) == conversation
        assert row.code == 'expired_after_90_days'
        assert row.expired_at is not None
        stored = {column.name for column in AiExpiryAudit.__table__.columns}
        assert stored == {'id', 'conversation_id', 'expired_at', 'code'}
        stored_fields = set(row.__dict__)
        assert {'id', 'conversation_id', 'expired_at', 'code', '_sa_instance_state'} == stored_fields
    assert audit(engine) == [(conversation, 'expired_after_90_days')]
    assert assistant.get(f'{URL}/{conversation}').status_code == 404


def test_the_90_days_count_from_the_last_message(assistant, engine, fake_clock):
    tenured = start(assistant)
    append(engine, tenured, 'Primera')
    fake_clock.advance(timedelta(days=29))
    renew(assistant)
    assert assistant.get(URL).status_code == 200
    fake_clock.advance(timedelta(days=29))
    renew(assistant)
    assert assistant.get(URL).status_code == 200
    fake_clock.advance(timedelta(days=29))
    renew(assistant)
    assert counts(engine)[0] == 1

    fake_clock.advance(timedelta(days=4))
    renew(assistant)
    assert assistant.get(URL).json() == []
    assert counts(engine)[0] == 0
    assert audit(engine) == [(tenured, 'expired_after_90_days')]

    revived = start(assistant)
    append(engine, revived, 'Vuelve')
    fake_clock.advance(timedelta(days=89))
    renew(assistant)
    append(engine, revived, 'Reactiva')
    fake_clock.advance(timedelta(days=89))
    renew(assistant)
    assert [row['id'] for row in assistant.get(URL).json()] == [revived]

    voluntary = start(assistant)
    append(engine, voluntary, 'Se borra a mano')
    assert assistant.delete(f'{URL}/{voluntary}', headers=headers(assistant)).status_code == 204
    fake_clock.advance(timedelta(days=365))
    renew(assistant)
    assert assistant.get(URL).json() == []
    assert [str(row.conversation_id) for row in _audits(engine)] == [tenured, revived]


def _audits(engine):
    with Session(engine) as db:
        return list(db.scalars(select(AiExpiryAudit).order_by(AiExpiryAudit.expired_at,
                                                              AiExpiryAudit.id)))


def test_a_member_without_conversations_is_untouched(assistant, engine, fake_clock):
    assert assistant.get(URL).json() == []
    with Session(engine, expire_on_commit=False) as db:
        row = db.scalar(select(Member).where(Member.email == 'a@example.com'))
        identity = row.id
    fake_clock.advance(timedelta(days=400))
    renew(assistant)
    assert assistant.get(URL).json() == []
    assert audit(engine) == []
    with Session(engine) as db:
        assert db.get(Member, identity) is not None
