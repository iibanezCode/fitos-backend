import json
from datetime import timedelta
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.config import load_config
from app.ai.deps import get_provider
from app.ai.provider import ProviderOk, RealProvider
from app.main import app
from app.models import AiAction, AiConversation, NutritionEntry, Routine
from tests.test_ai_conversations import append, start
from tests.test_nut_foods import create as create_food
from tests.test_rtn import create as create_routine, headers, member_client
from tests.test_ses import other_member


@pytest.fixture
def assistant(member_client, monkeypatch):
    monkeypatch.setenv('FITOS_AI_ASSISTANT_ENABLED', 'true')
    monkeypatch.setenv('FITOS_AI_PROVIDER', 'fake')
    return member_client


def send(client, conversation, text='Prepara la acción'):
    return client.post(f'/api/ai/conversations/{conversation}/messages',
                       json={'text': text}, headers=headers(client))


def scripted(action, answer='He preparado una propuesta.'):
    class Provider:
        calls = []

        def complete(self, operation, messages):
            self.calls.append(operation)
            if operation == 'planning':
                return ProviderOk(json.dumps({'safety': 'safe', 'refusal': None, 'range': None, 'tools': []}))
            return ProviderOk(json.dumps({'text': answer, 'sources': [], 'action': action}))
    return Provider()


def proposed(client, action, text='Prepara la acción'):
    provider = scripted(action)
    app.dependency_overrides[get_provider] = lambda: provider
    try:
        conversation = start(client)
        response = send(client, conversation, text)
    finally:
        app.dependency_overrides.pop(get_provider, None)
    assert response.status_code == 200, response.text
    return conversation, response.json()['message']


def meal_action(food='Avena', day='2026-01-01', meal='Desayuno', quantity=150):
    return {'type': 'log_meal', 'date': day, 'meal': meal,
            'entries': [{'name': food, 'quantity': quantity, 'unit': 'g'}]}


def test_log_meal_uses_the_member_foods(assistant, engine):
    food = create_food(assistant, name='Avena')
    meal = next(row for row in assistant.get('/api/nutrition/meals').json()
                if row['name'] == 'Desayuno')
    before = assistant.get('/api/nutrition/entries', params={'date': '2026-01-01'}).json()
    conversation, message = proposed(assistant, meal_action())
    action = message['action']
    assert action['type'] == 'log_meal' and action['status'] == 'pending'
    assert action['payload']['date'] == '2026-01-01'
    assert action['payload']['meal_id'] == meal['id']
    item = action['payload']['entries'][0]
    assert item['food_id'] == food['id'] and item['quantity'] == 150
    assert item['kcal'] == 555 and item['protein'] == 19.5
    assert assistant.get(f'/api/ai/conversations/{conversation}').json()['messages'][-1]['action'] == action
    assert assistant.get('/api/nutrition/entries', params={'date': '2026-01-01'}).json() == before


def test_log_meal_asks_when_the_meal_or_the_day_is_missing(assistant, engine):
    create_food(assistant, name='Avena')
    assistant.get('/api/nutrition/meals')
    for action in (meal_action(meal=None), meal_action(day=None),
                   meal_action(day='2026-01-02')):
        _, message = proposed(assistant, action)
        assert message['action'] is None and '¿' in message['text']
    with Session(engine) as db:
        assert db.query(AiAction).count() == 0


def test_create_routine_uses_catalog_exercises(assistant, engine):
    exercise = assistant.get('/api/exercises').json()[0]
    action = {'type': 'create_routine', 'name': 'Plan', 'exercises': [
        {'name': exercise['name'], 'sets': 3, 'reps': 12},
        {'name': 'Inventado', 'sets': 2, 'reps': 8}]}
    _, message = proposed(assistant, action)
    payload = message['action']['payload']
    assert payload['exercises'] == [{'exercise_id': exercise['id'], 'name': exercise['name'],
                                     'sets': 3, 'reps': 12}]
    assert payload['rejected'] == ['Inventado']
    with Session(engine) as db:
        assert db.query(Routine).count() == 0
    for bad in (0, 11):
        action['exercises'][0]['sets'] = bad
        assert proposed(assistant, action)[1]['action'] is None


def test_other_action_types_are_dropped(assistant, engine):
    for kind in ('adjust_nutrition_target', 'delete_food', None):
        _, message = proposed(assistant, {'type': kind, 'payload': {'unsafe': True}})
        assert message['action'] is None and message['text']
    with Session(engine) as db:
        assert db.query(AiAction).count() == 0


def pending(assistant, engine):
    conversation = start(assistant)
    append(engine, conversation, 'Propuesta', action={
        'type': 'log_meal', 'payload': {'date': '2026-01-01'}})
    action = assistant.get(f'/api/ai/conversations/{conversation}').json()['messages'][-1]['action']
    return conversation, action['id']


def test_saving_accepts_and_discarding_writes_nothing(assistant, engine):
    _, accepted = pending(assistant, engine)
    _, discarded = pending(assistant, engine)
    meal = assistant.get('/api/nutrition/meals').json()[0]
    saved = assistant.post('/api/nutrition/entries/quick', headers=headers(assistant), json={
        'date': '2026-01-01', 'meal_id': meal['id'], 'kcal': 100,
        'protein': 10, 'carbs': 10, 'fat': 2})
    assert saved.status_code == 201
    assert assistant.post(f'/api/ai/actions/{accepted}/accepted', headers=headers(assistant),
                          json={'resource_id': saved.json()['id']}).status_code == 204
    assert assistant.post(f'/api/ai/actions/{discarded}/discard', headers=headers(assistant)).status_code == 204
    assert assistant.get(f'/api/ai/actions/{accepted}').json()['status'] == 'accepted'
    assert assistant.get(f'/api/ai/actions/{discarded}').json()['status'] == 'discarded'
    with Session(engine) as db:
        assert db.query(NutritionEntry).count() == 1


def test_a_resolved_action_is_not_resolved_again(assistant, engine):
    _, action = pending(assistant, engine)
    assert assistant.post(f'/api/ai/actions/{action}/discard', headers=headers(assistant)).status_code == 204
    for suffix in ('discard', 'accepted'):
        kwargs = {'json': {'resource_id': 'saved'}} if suffix == 'accepted' else {}
        response = assistant.post(f'/api/ai/actions/{action}/{suffix}',
                                  headers=headers(assistant), **kwargs)
        assert response.status_code == 409 and response.json()['error']['code'] == 'already_resolved'
    assert assistant.get(f'/api/ai/actions/{action}').json()['status'] == 'discarded'


def test_actions_are_private(assistant, engine, client_factory, outbox):
    _, action = pending(assistant, engine)
    other = other_member(client_factory, outbox)
    assert other.get(f'/api/ai/actions/{action}').status_code == 404
    assert other.post(f'/api/ai/actions/{action}/discard', headers=headers(other)).status_code == 404
    assert other.post(f'/api/ai/actions/{action}/accepted', headers=headers(other),
                      json={'resource_id': 'saved'}).status_code == 404
    assert assistant.get(f'/api/ai/actions/{action}').json()['status'] == 'pending'


def test_deleting_a_conversation_asks_for_confirmation(assistant, engine):
    conversation, action = pending(assistant, engine)
    create_routine(assistant, 'Guardada')
    assert assistant.get(f'/api/ai/actions/{action}').status_code == 200
    assert assistant.delete(f'/api/ai/conversations/{conversation}', headers=headers(assistant)).status_code == 204
    assert assistant.get(f'/api/ai/actions/{action}').status_code == 404
    with Session(engine) as db:
        assert db.query(Routine).count() == 1


def test_the_lazy_sweep_removes_expired_conversations(assistant, engine, fake_clock):
    old, old_action = pending(assistant, engine)
    fake_clock.advance(timedelta(days=2))
    recent, recent_action = pending(assistant, engine)
    fake_clock.advance(timedelta(days=89))
    from tests.test_auth_session import login
    assert login(assistant, email='a@example.com').status_code == 200
    assert assistant.get('/api/ai/conversations').status_code == 200
    assert assistant.get(f'/api/ai/actions/{old_action}').status_code == 404
    assert assistant.get(f'/api/ai/actions/{recent_action}').status_code == 200


def test_with_the_flag_off_every_assistant_route_is_refused(assistant, engine,
                                                            client_factory, monkeypatch):
    _, action = pending(assistant, engine)
    anonymous = client_factory()
    assert anonymous.get(f'/api/ai/actions/{action}').status_code == 401
    assert anonymous.post(f'/api/ai/actions/{action}/discard').status_code == 401
    assert anonymous.post(f'/api/ai/actions/{action}/accepted',
                          json={'resource_id': 'saved'}).status_code == 401
    monkeypatch.setenv('FITOS_AI_ASSISTANT_ENABLED', 'false')
    for method, suffix, kwargs in (
        ('get', '', {}), ('post', '/discard', {}),
        ('post', '/accepted', {'json': {'resource_id': 'saved'}})):
        response = getattr(assistant, method)(f'/api/ai/actions/{action}{suffix}',
                                              headers=headers(assistant), **kwargs)
        assert response.status_code == 403
        assert response.json()['error']['code'] == 'assistant_disabled'


def test_real_provider_path_supports_action_turns_and_medical_refusal(assistant, engine):
    create_food(assistant, name='Avena')
    meal = assistant.get('/api/nutrition/meals').json()[0]
    entry = assistant.post('/api/nutrition/entries/quick', headers=headers(assistant), json={
        'date': '2026-01-01', 'meal_id': meal['id'], 'kcal': 100,
        'protein': 10, 'carbs': 10, 'fat': 2})
    assert entry.status_code == 201
    exercise = assistant.get('/api/exercises').json()[0]
    def plan(tools=None, span=None, refusal=None):
        return {'safety': 'safe', 'refusal': refusal, 'range': span, 'tools': tools or []}
    outputs = [
        plan([{'name': 'nutrition_summary', 'arguments': {}}],
             {'from': '2026-01-01', 'to': '2026-01-01'}),
        {'text': 'Calorías totales: 100.', 'sources': [], 'action': None},
        plan(),
        {'text': 'Puedo preparar la comida.', 'sources': [], 'action': meal_action()},
        plan(),
        {'text': 'Puedo preparar una rutina.', 'sources': [], 'action': {
            'type': 'create_routine', 'name': 'Plan', 'exercises': [
                {'name': exercise['name'], 'sets': 3, 'reps': 10}]}},
        plan(refusal='medical'),
    ]
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={'choices': [{'message': {'content': json.dumps(outputs.pop(0))}}]})
    provider = RealProvider(load_config({'DEVEXPERT_API_KEY': 'test',
                                         'DEVEXPERT_BASE_URL': 'https://test.invalid/v1'}),
                            httpx.MockTransport(handler))
    app.dependency_overrides[get_provider] = lambda: provider
    try:
        conversation = start(assistant)
        figure = send(assistant, conversation, '¿Cuántas calorías consumí hoy?')
        meal = send(assistant, conversation, 'Registra avena hoy en desayuno')
        routine = send(assistant, conversation, 'Crea una rutina')
        medical = send(assistant, conversation, '¿Qué medicación debo tomar?')
    finally:
        app.dependency_overrides.pop(get_provider, None)
    assert figure.status_code == 200 and figure.json()['message']['facts'][0]['value'] == 100
    assert meal.status_code == 200 and meal.json()['message']['action']['type'] == 'log_meal'
    assert routine.status_code == 200 and routine.json()['message']['action']['type'] == 'create_routine'
    assert medical.status_code == 200 and medical.json()['message']['refusal'] == 'medical'
    assert medical.json()['message']['action'] is None and len(calls) == 7
