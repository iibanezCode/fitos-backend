import json
import logging
import socket

import httpx
import pytest

from app.ai.degradation import MESSAGES, PROVIDER_ERROR, Degraded
from app.ai.provider import ProviderOk, RealProvider
from app.ai.config import load_config
from app.main import app
from tests.test_rtn import headers, member_client

URL = '/api/ai/conversations'


class Scripted:
    def __init__(self, plan, answer=None):
        self.plan = plan
        self.answer = answer
        self.calls = []

    def complete(self, operation, messages):
        self.calls.append((operation, messages))
        value = self.plan if operation == 'planning' else self.answer
        return value if isinstance(value, Degraded) else ProviderOk(json.dumps(value))


@pytest.fixture
def chat(member_client, monkeypatch):
    monkeypatch.setenv('FITOS_AI_ASSISTANT_ENABLED', 'true')
    monkeypatch.setenv('FITOS_AI_PROVIDER', 'fake')
    return member_client


def open_conversation(client):
    result = client.post(URL, headers=headers(client))
    assert result.status_code == 201, result.text
    return result.json()['id']


def turn(client, conversation, text):
    return client.post(f'{URL}/{conversation}/messages', json={'text': text},
                       headers=headers(client))


def test_a_missing_key_or_a_bad_configuration_degrades_the_turn(chat, monkeypatch):
    monkeypatch.setenv('FITOS_AI_PROVIDER', 'real')
    monkeypatch.delenv('DEVEXPERT_API_KEY', raising=False)
    def fail(*args, **kwargs):
        raise AssertionError('network called')
    monkeypatch.setattr(socket.socket, 'connect', fail)
    conversation = open_conversation(chat)
    result = turn(chat, conversation, 'Hola')
    assert result.status_code == 200
    assert result.json() == {'degraded': {'code': 'missing_api_key',
                                          'message': MESSAGES['missing_api_key']}}
    assert chat.get('/api/ai/status').status_code == 200
    assert chat.get('/api/health').status_code == 200

    monkeypatch.setenv('DEVEXPERT_API_KEY', 'unique-key')
    monkeypatch.setenv('DEVEXPERT_CHAT_MODEL', '')
    result = turn(chat, conversation, 'Hola')
    assert result.json() == {'degraded': {'code': 'invalid_configuration',
                                          'message': MESSAGES['invalid_configuration']}}
    assert chat.get(f'{URL}/{conversation}').json()['messages'] == []


def test_a_failed_turn_is_not_stored_or_reused(chat, engine, monkeypatch):
    from app.ai.deps import get_provider
    conversation = open_conversation(chat)
    failed = Scripted(Degraded(PROVIDER_ERROR))
    app.dependency_overrides[get_provider] = lambda: failed
    try:
        result = turn(chat, conversation, 'pregunta fallida')
    finally:
        app.dependency_overrides.pop(get_provider, None)
    assert result.json()['degraded']['code'] == 'provider_error'
    assert chat.get(f'{URL}/{conversation}').json()['messages'] == []
    assert chat.get(URL).json() == []

    good = Scripted({'safety': 'safe', 'refusal': None, 'range': None, 'tools': []}, {'text': 'ok'})
    app.dependency_overrides[get_provider] = lambda: good
    try:
        result = turn(chat, conversation, 'pregunta buena')
    finally:
        app.dependency_overrides.pop(get_provider, None)
    assert result.status_code == 200 and result.json()['message']['text'] == 'ok'
    assert [message['text'] for message in chat.get(f'{URL}/{conversation}').json()['messages']] == [
        'pregunta buena', 'ok']
    sent = json.dumps(good.calls, ensure_ascii=False)
    assert 'pregunta fallida' not in sent and 'pregunta buena' in sent
    rows = chat.get(URL).json()
    assert len(rows) == 1 and rows[0]['title'] == 'pregunta buena'


def test_responses_and_logs_carry_no_secrets_or_content(chat, monkeypatch, caplog):
    key = 'unique-secret-key'
    monkeypatch.setenv('FITOS_AI_PROVIDER', 'real')
    monkeypatch.setenv('DEVEXPERT_API_KEY', key)
    prompt = 'mi pregunta privada'

    def handler(request):
        body = json.loads(request.content)
        system = body['messages'][0]['content']
        if 'You plan' in system:
            content = {'safety': 'safe', 'refusal': None, 'range': None, 'tools': []}
        else:
            content = {'text': 'Respuesta segura'}
        return httpx.Response(200, json={'choices': [{'message': {'content': json.dumps(content)}}],
                                         'usage': {'prompt_tokens': 3, 'completion_tokens': 4}})

    provider = RealProvider(load_config({'DEVEXPERT_API_KEY': key}), httpx.MockTransport(handler))
    import app.ai.deps as deps
    original = app.dependency_overrides.get(deps.get_provider)
    app.dependency_overrides[deps.get_provider] = lambda: provider
    try:
        conversation = open_conversation(chat)
        with caplog.at_level(logging.INFO, logger='fitos.ai'):
            result = turn(chat, conversation, prompt)
    finally:
        if original is None:
            app.dependency_overrides.pop(deps.get_provider, None)
        else:
            app.dependency_overrides[deps.get_provider] = original
    assert result.status_code == 200 and result.json()['message']['text'] == 'Respuesta segura'

    failing = RealProvider(load_config({'DEVEXPERT_API_KEY': key}),
                           httpx.MockTransport(lambda request: httpx.Response(500, text='cuerpo privado')))
    app.dependency_overrides[deps.get_provider] = lambda: failing
    try:
        conversation = open_conversation(chat)
        with caplog.at_level(logging.INFO, logger='fitos.ai'):
            broken = turn(chat, conversation, prompt)
    finally:
        app.dependency_overrides.pop(deps.get_provider, None)
    assert broken.json()['degraded']['code'] == 'provider_unavailable'

    payload = result.text + broken.text + str(result.headers) + str(broken.headers)
    for secret in (key, prompt, 'cuerpo privado', 'Traceback'):
        assert secret not in payload

    records = [record.getMessage() for record in caplog.records
               if record.name == 'fitos.ai' and record.getMessage().startswith('operation=')]
    assert records
    allowed = {'operation', 'provider', 'model', 'latency_ms', 'prompt_tokens',
               'completion_tokens', 'outcome'}
    for record in records:
        pairs = dict(item.split('=', 1) for item in record.split(' ') if '=' in item)
        assert set(pairs) == allowed
        assert 'operation=' in record and 'outcome=' in record
    joined = '\n'.join(records)
    assert key not in joined and prompt not in joined and 'cuerpo privado' not in joined
