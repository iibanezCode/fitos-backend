from datetime import timedelta
from uuid import UUID
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.conversations import append_turn
from app.ai.deps import get_provider
from app.main import app
from app.models import (AiAction, AiConversation, AiMessage, Member, NutritionEntry,
                        Routine)
from tests.test_rtn import create as create_routine, headers, member_client
from tests.test_ses import other_member

URL = '/api/ai/conversations'


@pytest.fixture
def assistant(member_client, monkeypatch):
    monkeypatch.setenv('FITOS_AI_ASSISTANT_ENABLED', 'true')
    monkeypatch.setenv('FITOS_AI_PROVIDER', 'fake')
    return member_client


def start(client):
    result = client.post(URL, headers=headers(client))
    assert result.status_code == 201, result.text
    return result.json()['id']


def member(engine, email='a@example.com'):
    with Session(engine) as db:
        return db.scalar(select(Member).where(Member.email == email))


def append(engine, conversation_id, user_text, **answer):
    values = {'text': 'Respuesta', 'range': None, 'facts': [], 'sources': [],
              'refusal': None, 'action': None, **answer}
    with Session(engine) as db:
        conversation = db.get(AiConversation, UUID(conversation_id))
        _, assistant = append_turn(db, conversation, user_text, values)
        return str(assistant.id)


def test_conversations_are_listed_newest_first_with_a_title(assistant, engine, fake_clock):
    empty = start(assistant)
    older = start(assistant)
    first_message = 'Primera pregunta con un texto bastante mas largo que sesenta caracteres para recortar'
    append(engine, older, first_message)
    fake_clock.advance(timedelta(hours=1))
    newer = start(assistant)
    append(engine, newer, 'Segunda pregunta')

    result = assistant.get(URL)
    assert result.status_code == 200
    rows = result.json()
    assert [row['id'] for row in rows] == [newer, older]
    assert [row['title'] for row in rows] == ['Segunda pregunta', first_message[:60]]
    assert all(row['last_message_at'] for row in rows)
    assert empty not in {row['id'] for row in rows}


def test_a_conversation_is_read_with_its_messages_in_order(assistant, engine, fake_clock):
    conversation = start(assistant)
    append(engine, conversation, '¿Cuantos entrenamientos he hecho?',
           text='Has hecho 3 entrenamientos.', range={'from': '2025-12-03', 'to': '2026-01-01'},
           facts=[{'label': 'Entrenamientos', 'value': 3, 'unit': None}],
           sources=[{'kind': 'workout', 'id': 'b' * 32}],
           action={'type': 'log_meal', 'payload': {'date': '2026-01-01'}})
    fake_clock.advance(timedelta(minutes=5))
    append(engine, conversation, 'Gracias', text='De nada.')

    result = assistant.get(f'{URL}/{conversation}')
    assert result.status_code == 200
    body = result.json()
    assert body['id'] == conversation
    roles = [message['role'] for message in body['messages']]
    assert roles == ['user', 'assistant', 'user', 'assistant']
    first = body['messages'][1]
    assert first['text'] == 'Has hecho 3 entrenamientos.'
    assert first['range'] == {'from': '2025-12-03', 'to': '2026-01-01'}
    assert first['facts'] == [{'label': 'Entrenamientos', 'value': 3.0, 'unit': None}]
    assert first['sources'] == [{'kind': 'workout', 'id': 'b' * 32}]
    assert first['refusal'] is None
    assert first['action']['type'] == 'log_meal' and first['action']['status'] == 'pending'


def test_deleting_a_conversation_asks_for_confirmation(assistant, engine):
    conversation = start(assistant)
    append(engine, conversation, 'Registra comida',
           action={'type': 'log_meal', 'payload': {'date': '2026-01-01'}})
    append(engine, conversation, 'Crea rutina',
           action={'type': 'create_routine', 'payload': {'name': 'Pecho'}})
    with Session(engine) as db:
        actions = db.scalars(select(AiAction).where(
            AiAction.conversation_id == UUID(conversation))).all()
        assert len(actions) == 2
        actions[0].status = 'accepted'
        actions[1].status = 'discarded'
        db.commit()

    meal = assistant.get('/api/nutrition/meals').json()[0]
    entry = assistant.post('/api/nutrition/entries/quick', headers=headers(assistant), json={
        'date': '2026-01-01', 'meal_id': meal['id'], 'kcal': 100, 'protein': 10,
        'carbs': 10, 'fat': 2})
    assert entry.status_code == 201
    routine = create_routine(assistant, 'Guardada')

    result = assistant.delete(f'{URL}/{conversation}', headers=headers(assistant))
    assert result.status_code == 204
    with Session(engine) as db:
        assert db.get(AiConversation, UUID(conversation)) is None
        assert db.query(AiMessage).filter(AiMessage.conversation_id == UUID(conversation)).count() == 0
        assert db.query(AiAction).filter(AiAction.conversation_id == UUID(conversation)).count() == 0
        assert db.query(NutritionEntry).filter(NutritionEntry.id == UUID(entry.json()['id'])).count() == 1
        assert db.query(Routine).filter(Routine.id == UUID(routine['id'])).count() == 1

    kept = start(assistant)
    append(engine, kept, 'Sigue aqui')
    assert assistant.get(f'{URL}/{kept}').status_code == 200
    assert assistant.get(f'{URL}/{kept}').json()['messages'][0]['text'] == 'Sigue aqui'


def test_conversations_are_private(assistant, engine, client_factory, outbox, monkeypatch):
    monkeypatch.setenv('FITOS_AI_ASSISTANT_ENABLED', 'true')
    monkeypatch.setenv('FITOS_AI_PROVIDER', 'fake')
    conversation = start(assistant)
    append(engine, conversation, 'Privado')
    other = other_member(client_factory, outbox)

    assert other.get(f'{URL}/{conversation}').status_code == 404
    assert other.post(f'{URL}/{conversation}/messages', headers=headers(other),
                      json={'text': 'Intruso'}).status_code == 404
    assert other.delete(f'{URL}/{conversation}', headers=headers(other)).status_code == 404

    theirs = start(other)
    append(engine, theirs, 'Del otro')
    assert assistant.get(f'{URL}/{theirs}').status_code == 404

    with Session(engine) as db:
        assert db.query(AiMessage).filter(AiMessage.conversation_id == UUID(conversation)).count() == 2
        assert [row.text for row in db.scalars(select(AiMessage).where(
            AiMessage.conversation_id == UUID(conversation)).order_by(AiMessage.position))] == [
            'Privado', 'Respuesta']


def test_with_the_flag_off_every_assistant_route_is_refused(assistant, monkeypatch):
    class Recorder:
        def __init__(self):
            self.calls = []

        def complete(self, operation, messages):
            self.calls.append(operation)

    recorder = Recorder()
    app.dependency_overrides[get_provider] = lambda: recorder
    monkeypatch.setenv('FITOS_AI_ASSISTANT_ENABLED', 'false')
    try:
        assert assistant.get('/api/ai/status').json()['enabled'] is False
        for method, path in [('get', URL), ('post', URL),
                             ('get', f'{URL}/{"a" * 32}'), ('delete', f'{URL}/{"a" * 32}'),
                             ('post', f'{URL}/{"a" * 32}/messages')]:
            response = getattr(assistant, method)(
                path, headers=headers(assistant),
                **({'json': {'text': 'Hola'}} if path.endswith('/messages') else {}))
            assert response.status_code == 403, (method, path, response.text)
            assert response.json() == {'error': {'code': 'assistant_disabled'}}
        assert recorder.calls == []
    finally:
        app.dependency_overrides.pop(get_provider, None)
