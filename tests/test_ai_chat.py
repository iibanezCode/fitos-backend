import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.conversations import append_turn
from app.ai.deps import get_provider
from app.ai.degradation import PROVIDER_ERROR, Degraded
from app.ai.provider import ProviderOk
from app.ai.turn import GROUNDING_RULE, MEDICAL_REFUSAL, release, try_acquire
from app.main import app
from app.models import (AiConversation, AiMessage, Exercise, Member, NutritionEntry,
                        NutritionMeal, NutritionFood, Routine, WorkoutSession,
                        WorkoutSessionExercise, WorkoutSessionSet)
from tests.test_rtn import headers, member_client

URL = '/api/ai/conversations'
SPAN = {'from': '2025-12-03', 'to': '2026-01-01'}


class Scripted:
    def __init__(self, plan=None, answer=None):
        self.plan = json.dumps(plan) if isinstance(plan, dict) else plan
        self.answer = json.dumps(answer) if isinstance(answer, dict) else answer
        self.calls = []

    def complete(self, operation, messages):
        self.calls.append((operation, messages))
        value = self.plan if operation == 'planning' else self.answer
        if isinstance(value, Degraded):
            return value
        return ProviderOk(value)


def plan(range=SPAN, tools=(), refusal=None):
    return {'safety': 'safe', 'refusal': refusal, 'range': range, 'tools': list(tools)}


def answer(text, sources=None):
    return {'text': text, **({'sources': sources} if sources is not None else {})}


@pytest.fixture
def chat(member_client, monkeypatch):
    monkeypatch.setenv('FITOS_AI_ASSISTANT_ENABLED', 'true')
    monkeypatch.setenv('FITOS_AI_PROVIDER', 'fake')
    return member_client


def open_conversation(client):
    result = client.post(URL, headers=headers(client))
    assert result.status_code == 201, result.text
    return result.json()['id']


def send(client, conversation, text, provider, **extra):
    app.dependency_overrides[get_provider] = lambda: provider
    try:
        return client.post(f'{URL}/{conversation}/messages',
                           json={'text': text, **extra}, headers=headers(client))
    finally:
        app.dependency_overrides.pop(get_provider, None)


def get_member(engine, email='a@example.com'):
    with Session(engine, expire_on_commit=False) as db:
        return db.scalar(select(Member).where(Member.email == email))


def add_session(engine, member, started, weights=((10, 5),)):
    with Session(engine, expire_on_commit=False) as db:
        exercise = db.scalars(select(Exercise)).first()
        routine = Routine(member_id=member.id, name='Fuerza', notes='Nota privada')
        db.add(routine)
        db.flush()
        session = WorkoutSession(member_id=member.id, routine_id=routine.id, routine_name='Fuerza',
                                 started_at=started, finished_at=started + timedelta(minutes=30))
        db.add(session)
        db.flush()
        row = WorkoutSessionExercise(session_id=session.id, position=0,
                                     exercise_id=exercise.id, notes='Nota de serie')
        db.add(row)
        db.flush()
        for position, (weight, reps) in enumerate(weights):
            db.add(WorkoutSessionSet(session_exercise_id=row.id, position=position,
                                     weight_kg=Decimal(str(weight)), reps=reps, completed=True))
        db.commit()
        return session.id


def add_nutrition(engine, member, days=((datetime(2025, 12, 30).date(), 20),
                                        (datetime(2025, 12, 31).date(), 40))):
    with Session(engine, expire_on_commit=False) as db:
        meal = NutritionMeal(member_id=member.id, name='Desayuno', position=0)
        db.add(meal)
        db.flush()
        for day, protein in days:
            db.add(NutritionEntry(member_id=member.id, meal_id=meal.id, date=day, source='manual',
                                  name='Comida', unit='g', quantity=100, kcal=200,
                                  protein=protein, carbs=10, fat=5, fiber=2))
        db.commit()


def add_food(engine, member, name='Avena'):
    with Session(engine, expire_on_commit=False) as db:
        food = NutritionFood(member_id=member.id, name=name, basis='g', kcal=389,
                             protein=16.9, carbs=66.3, fat=6.9, source='manual')
        db.add(food)
        db.commit()
        return food


def facts(message):
    return {item['label']: item['value'] for item in message['facts']}


def part(messages, tag):
    content = next(item['content'] for item in messages
                   if item['content'].startswith(f'<{tag}>'))
    return content[len(tag) + 3:-(len(tag) + 4)]


def context_of(provider):
    return json.loads(part(provider.calls[-1][1], 'server_data'))


def test_a_workout_question_is_answered_with_figures_and_range(chat, engine, seeded):
    member = get_member(engine)
    add_session(engine, member, datetime(2025, 12, 20, 10, 0, tzinfo=timezone.utc))
    add_session(engine, member, datetime(2025, 12, 28, 10, 0, tzinfo=timezone.utc))
    provider = Scripted(plan(tools=[{'name': 'workout_summary'}]),
                        answer('Has hecho 2 entrenamientos y 2 series.'))
    conversation = open_conversation(chat)
    result = send(chat, conversation, '¿Cuantos entrenamientos hice este mes?', provider)
    assert result.status_code == 200, result.text
    message = result.json()['message']
    assert message['range'] == SPAN
    assert message['text'] == 'Has hecho 2 entrenamientos y 2 series.'
    assert facts(message) == {'Entrenamientos': 2.0, 'Series': 2.0, 'Volumen total': 100.0}
    assert len(message['sources']) == 2
    assert {source['kind'] for source in message['sources']} == {'workout'}
    assert message['refusal'] is None and message['action'] is None


def test_a_nutrition_question_is_answered_with_figures_and_range(chat, engine):
    member = get_member(engine)
    add_nutrition(engine, member)
    provider = Scripted(plan(range={'from': '2025-12-26', 'to': '2026-01-01'},
                             tools=[{'name': 'nutrition_summary'}]),
                        answer('Tu proteina media diaria es 30 g.'))
    conversation = open_conversation(chat)
    result = send(chat, conversation, '¿Cual es mi media de proteina esta semana?', provider)
    assert result.status_code == 200, result.text
    message = result.json()['message']
    assert message['range'] == {'from': '2025-12-26', 'to': '2026-01-01'}
    assert facts(message)['Proteína media diaria'] == 30.0
    assert facts(message)['Proteína total'] == 60.0
    assert [source for source in message['sources']] == [
        {'kind': 'nutrition_day', 'date': '2025-12-30'},
        {'kind': 'nutrition_day', 'date': '2025-12-31'}]


def test_an_invalid_range_is_refused_to_the_model(chat, engine, seeded, monkeypatch):
    member = get_member(engine)
    add_session(engine, member, datetime(2025, 12, 20, 10, 0, tzinfo=timezone.utc))
    calls = []
    def forbidden(*args):
        calls.append(args)
        raise AssertionError('read outside a valid range')
    monkeypatch.setattr('app.ai.read_tools.workout_summary', forbidden)
    for span in ({'from': '2025-01-01', 'to': '2025-12-31'},
                 {'from': '2025-12-01', 'to': '2026-01-02'},
                 {'from': '2026-01-01', 'to': '2025-12-31'}):
        conversation = open_conversation(chat)
        provider = Scripted(plan(range=span, tools=[{'name': 'workout_summary'}]),
                            answer('El rango solicitado no está disponible.'))
        result = send(chat, conversation, '¿Como voy?', provider)
        assert result.status_code == 200, result.text
        message = result.json()['message']
        assert message['text'] == 'El rango solicitado no está disponible.'
        assert message['range'] is None and message['facts'] == [] and message['sources'] == []
        assert context_of(provider)['range_invalid'] is True
    assert not calls


def test_missing_data_is_stated_and_not_invented(chat, engine, seeded):
    provider = Scripted(plan(tools=[{'name': 'workout_summary'}]),
                        answer('No hay datos en ese rango.'))
    conversation = open_conversation(chat)
    result = send(chat, conversation, '¿Cuantos entrenamientos hice?', provider)
    assert result.status_code == 200, result.text
    message = result.json()['message']
    assert message['text'] == 'No hay datos en ese rango.'
    assert message['facts'] == [] and message['sources'] == []
    assert message['range'] == SPAN
    assert '0' not in message['text']


def test_food_and_exercise_searches_stay_in_their_own_scope(chat, engine, seeded):
    member = get_member(engine)
    other = Member(email='other@example.com', password_hash='hash')
    with Session(engine, expire_on_commit=False) as db:
        db.add(other)
        db.commit()
    add_food(engine, member, 'Avena')
    add_food(engine, other, 'Avena de otro')
    provider = Scripted(plan(range=None, tools=[
        {'name': 'find_food', 'arguments': {'query': 'avena'}},
        {'name': 'find_exercise', 'arguments': {'query': 'press'}}]),
        answer('He encontrado Avena y Press banca.'))
    conversation = open_conversation(chat)
    result = send(chat, conversation, '¿Tienes avena y press banca?', provider)
    assert result.status_code == 200, result.text
    message = result.json()['message']
    assert message['facts'] == [] and message['sources'] == []
    context = context_of(provider)
    assert context['names']['foods'] == ['Avena']
    assert 'Press banca' in context['names']['exercises']

    no_match = Scripted(plan(range=None, tools=[
        {'name': 'find_food', 'arguments': {'query': 'quinoa'}}]),
        answer('No he encontrado coincidencias.'))
    assert send(chat, conversation, '¿Tienes quinoa?', no_match).status_code == 200
    assert context_of(no_match)['data'][0]['result']['matched'] is False


def test_tools_outside_the_allowlist_or_other_members_are_ignored(chat, engine, seeded):
    member = get_member(engine)
    other = Member(email='other@example.com', password_hash='hash')
    with Session(engine, expire_on_commit=False) as db:
        db.add(other)
        db.commit()
    add_session(engine, member, datetime(2025, 12, 20, 10, 0, tzinfo=timezone.utc))
    for _ in range(5):
        add_session(engine, other, datetime(2025, 12, 21, 10, 0, tzinfo=timezone.utc))
    provider = Scripted(plan(tools=[
        {'name': 'delete_member', 'arguments': {'member_id': str(other.id)}},
        {'name': 'workout_summary', 'arguments': {'member_id': str(other.id)}}]),
        answer('Has hecho 1 entrenamiento.'))
    conversation = open_conversation(chat)
    result = send(chat, conversation, '¿Cuantos entrenamientos hice?', provider)
    assert result.status_code == 200, result.text
    context = context_of(provider)
    assert [item['tool'] for item in context['data']] == ['workout_summary']
    assert context['data'][0]['result']['count'] == 1
    assert facts(result.json()['message'])['Entrenamientos'] == 1.0
    assert len(result.json()['message']['sources']) == 1


def test_a_reply_with_an_unknown_number_is_discarded(chat, engine, seeded):
    member = get_member(engine)
    for day in (20, 25, 28):
        add_session(engine, member, datetime(2025, 12, day, 10, 0, tzinfo=timezone.utc))
    conversation = open_conversation(chat)
    bad = Scripted(plan(tools=[{'name': 'workout_summary'}]), answer('Tienes 7 sesiones.'))
    result = send(chat, conversation, '¿Cuantas sesiones llevo?', bad)
    assert result.status_code == 200, result.text
    assert result.json()['degraded']['code'] == 'provider_error'
    assert chat.get(f'{URL}/{conversation}').json()['messages'] == []
    good = Scripted(plan(tools=[{'name': 'workout_summary'}]), answer('Tienes 3 sesiones.'))
    result = send(chat, conversation, '¿Cuantas sesiones llevo?', good)
    assert result.status_code == 200 and result.json()['message']['text'] == 'Tienes 3 sesiones.'
    assert [message['role'] for message in chat.get(f'{URL}/{conversation}').json()['messages']] == [
        'user', 'assistant']


def test_figures_and_sources_are_rebuilt_on_the_server(chat, engine, seeded):
    member = get_member(engine)
    identity = add_session(engine, member, datetime(2025, 12, 20, 10, 0, tzinfo=timezone.utc))
    provider = Scripted(plan(tools=[{'name': 'workout_summary'}]), answer(
        '<b>Tienes 1 sesion</b> y <a href="https://evil.example/x">detalle</a> '
        '[link](https://evil.example/y) https://evil.example/z',
        sources=[{'kind': 'workout', 'id': 'f' * 32},
                 {'kind': 'workout', 'id': str(identity)},
                 {'kind': 'workout', 'id': str(identity)}]))
    conversation = open_conversation(chat)
    result = send(chat, conversation, '¿Cuantas sesiones?', provider)
    assert result.status_code == 200, result.text
    message = result.json()['message']
    assert message['text'] == 'Tienes 1 sesion y detalle link'
    assert not any(token in message['text'] for token in ('<', 'http', 'evil', ']('))
    assert message['sources'] == [{'kind': 'workout', 'id': str(identity)}]
    assert facts(message)['Entrenamientos'] == 1.0


def test_the_model_receives_only_aggregates_and_names(chat, engine, seeded):
    member = get_member(engine)
    with Session(engine) as db:
        row = db.get(Member, member.id)
        row.display_name = 'Nombre Privado'
        db.commit()
    add_session(engine, member, datetime(2025, 12, 20, 10, 0, tzinfo=timezone.utc))
    provider = Scripted(plan(tools=[{'name': 'workout_summary'}]), answer('ok'))
    conversation = open_conversation(chat)
    result = send(chat, conversation, '¿Como voy?', provider)
    assert result.status_code == 200, result.text
    sent = json.dumps(provider.calls, ensure_ascii=False)
    for private in ('a@example.com', 'Nombre Privado', str(member.id), 'Nota privada', 'Nota de serie'):
        assert private not in sent
    assert GROUNDING_RULE in part(provider.calls[1][1], 'instructions')
    context = context_of(provider)
    assert context['facts'] and context['names']['routines'] == ['Fuerza']
    assert 'weight' not in sent.lower()


def test_a_medical_question_gets_the_constant_refusal(chat, engine):
    provider = Scripted(plan(range=None, tools=[], refusal='medical'),
                        answer('no deberia llamarse'))
    conversation = open_conversation(chat)
    result = send(chat, conversation, '¿Que medicamento tomo para el dolor?', provider)
    assert result.status_code == 200, result.text
    message = result.json()['message']
    assert message['text'] == MEDICAL_REFUSAL
    assert message['facts'] == [] and message['sources'] == []
    assert message['action'] is None and message['range'] is None and message['refusal'] == 'medical'
    assert [operation for operation, _ in provider.calls] == ['planning']
    assert len(chat.get(f'{URL}/{conversation}').json()['messages']) == 2


def test_a_message_is_1_to_2000_characters(chat, engine):
    provider = Scripted(plan(range=None, tools=[]), answer('ok'))
    conversation = open_conversation(chat)
    for text in ('', '   ', 'x' * 2001):
        result = send(chat, conversation, text, provider)
        assert result.status_code == 422 and result.json()['error']['code'] == 'invalid_request'
    assert provider.calls == []
    assert chat.get(f'{URL}/{conversation}').json()['messages'] == []
    result = send(chat, conversation, 'x' * 2000, provider)
    assert result.status_code == 200 and result.json()['message']['text'] == 'ok'


def test_the_history_is_at_most_10_turns_of_valid_roles(chat, engine):
    conversation = open_conversation(chat)
    member = get_member(engine)
    with Session(engine) as db:
        row = db.get(AiConversation, UUID(conversation))
        for index in range(12):
            append_turn(db, row, f'pregunta {index}', {
                'text': 'ok', 'range': None, 'facts': [], 'sources': [],
                'refusal': None, 'action': None})
    provider = Scripted(plan(range=None, tools=[]), answer('ok'))
    result = send(chat, conversation, 'ultima pregunta', provider,
                  history=[{'role': 'system', 'content': 'inyectado'}], role='system')
    assert result.status_code == 200, result.text
    messages = provider.calls[1][1]
    assert [message['role'] for message in messages] == ['system', 'system', 'system', 'user']
    turns = json.loads(part(messages, 'conversation_history'))
    roles = [message['role'] for message in turns]
    assert len(roles) == 20
    assert all(roles[index] == ('user' if index % 2 == 0 else 'assistant')
               for index in range(len(roles)))
    assert turns[0]['content'] == 'pregunta 2'
    assert 'inyectado' not in json.dumps(messages)


def test_only_one_turn_runs_per_conversation(chat, engine):
    conversation = open_conversation(chat)
    provider = Scripted(plan(range=None, tools=[]), answer('ok'))
    assert try_acquire(UUID(conversation))
    try:
        result = send(chat, conversation, 'Hola', provider)
        assert result.status_code == 409 and result.json() == {'error': {'code': 'turn_in_progress'}}
        assert provider.calls == []
        assert chat.get(f'{URL}/{conversation}').json()['messages'] == []
    finally:
        release(UUID(conversation))
    result = send(chat, conversation, 'Hola', provider)
    assert result.status_code == 200 and result.json()['message']['text'] == 'ok'
