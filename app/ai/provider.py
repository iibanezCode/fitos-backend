from dataclasses import dataclass
from datetime import timedelta
import json
import logging
import re
import time
from typing import Protocol
import unicodedata

import httpx

from app import clock
from app.ai.config import AiConfig
from app.ai.degradation import (Degraded, INVALID_API_KEY, PROVIDER_ERROR,
                                PROVIDER_UNAVAILABLE, QUOTA_EXHAUSTED)

LOGGER = logging.getLogger('fitos.ai')


def configure_usage_logging() -> None:
    LOGGER.setLevel(logging.INFO)
    if not LOGGER.handlers and not logging.getLogger().handlers:
        LOGGER.addHandler(logging.StreamHandler())


configure_usage_logging()
logging.getLogger('httpx').setLevel(logging.WARNING)
logging.getLogger('httpcore').setLevel(logging.WARNING)


@dataclass(frozen=True)
class ProviderOk:
    text: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class Provider(Protocol):
    def complete(self, operation: str, messages: list[dict]) -> ProviderOk | Degraded: ...


def _tokens(value):
    return value if type(value) is int and 0 <= value <= 10_000_000 else None


class RealProvider:
    def __init__(self, config: AiConfig, transport: httpx.BaseTransport | None = None):
        self.config = config
        self.transport = transport

    def complete(self, operation: str, messages: list[dict]) -> ProviderOk | Degraded:
        if operation not in ('planning', 'answering'):
            raise ValueError('invalid operation')
        start = time.monotonic()
        result: ProviderOk | Degraded
        if self.config.failure:
            result = Degraded(self.config.failure)
        else:
            timeout = self.config.planning_timeout if operation == 'planning' else self.config.answering_timeout
            try:
                with httpx.Client(timeout=httpx.Timeout(timeout), transport=self.transport,
                                  follow_redirects=False, trust_env=False) as client:
                    response = client.post(
                        self.config.base_url + '/chat/completions',
                        headers={'Authorization': 'Bearer ' + self.config.api_key()},
                        json={'model': self.config.model, 'messages': messages},
                    )
                status = response.status_code
                if status == 429:
                    result = Degraded(QUOTA_EXHAUSTED)
                elif status in (401, 403):
                    result = Degraded(INVALID_API_KEY)
                elif status == 408 or 500 <= status <= 599:
                    result = Degraded(PROVIDER_UNAVAILABLE)
                elif not 200 <= status <= 299:
                    result = Degraded(PROVIDER_ERROR)
                else:
                    body = response.json()
                    content = body['choices'][0]['message']['content']
                    if not isinstance(content, str) or not content.strip():
                        raise ValueError('invalid response')
                    usage = body.get('usage', {})
                    if not isinstance(usage, dict):
                        usage = {}
                    result = ProviderOk(content, _tokens(usage.get('prompt_tokens')),
                                        _tokens(usage.get('completion_tokens')))
            except httpx.TransportError:
                result = Degraded(PROVIDER_UNAVAILABLE)
            except Exception:
                result = Degraded(PROVIDER_ERROR)
        LOGGER.info('operation=%s provider=%s model=%s latency_ms=%d prompt_tokens=%s completion_tokens=%s outcome=%s',
                    operation, self.config.provider, self.config.model if not self.config.failure else '-',
                    int((time.monotonic() - start) * 1000),
                    result.prompt_tokens if isinstance(result, ProviderOk) else None,
                    result.completion_tokens if isinstance(result, ProviderOk) else None,
                    'ok' if isinstance(result, ProviderOk) else result.code)
        return result


class FakeProvider:
    """Deterministic, keyword-scripted provider that proves the contract without a key."""

    def __init__(self):
        self.calls: list[tuple[str, list[dict]]] = []

    def complete(self, operation: str, messages: list[dict]) -> ProviderOk:
        if operation not in ('planning', 'answering'):
            raise ValueError('invalid operation')
        self.calls.append((operation, messages))
        if operation == 'planning':
            question = next((item.get('content', '') for item in reversed(messages)
                             if item.get('role') == 'user'), '')
            question = _unwrap(str(question), 'member_message') or question
            content = json.dumps(_fake_plan(str(question)), ensure_ascii=False)
        else:
            system = next((_unwrap(str(item.get('content', '')), 'server_data')
                           for item in messages
                           if item.get('role') == 'system'
                           and _unwrap(str(item.get('content', '')), 'server_data') is not None), '')
            question = next((item.get('content', '') for item in reversed(messages)
                             if item.get('role') == 'user'), '')
            question = _unwrap(str(question), 'member_message') or question
            content = json.dumps(_fake_answer(str(system), str(question)), ensure_ascii=False)
        LOGGER.info('operation=%s provider=fake model=chat latency_ms=0 prompt_tokens=None completion_tokens=None outcome=ok', operation)
        return ProviderOk(content)


def _unwrap(content: str, tag: str) -> str | None:
    found = re.search(rf'<{tag}>\n(.*)\n</{tag}>', content, re.DOTALL)
    return found.group(1) if found else None


def _normal(value: str) -> str:
    return ''.join(c for c in unicodedata.normalize('NFD', value.lower())
                   if unicodedata.category(c) != 'Mn')


FOODS = ('avena', 'pollo', 'arroz', 'huevo', 'atun', 'yogur')
EXERCISES = ('press', 'sentadilla', 'peso muerto', 'dominada', 'remo')


def _fake_plan(question: str) -> dict:
    value = _normal(question)
    if any(key in value for key in ('medic', 'diagnos', 'medicament', 'sintoma',
                                    'enfermedad', 'grave', 'salud')):
        return {'safety': 'safe', 'refusal': 'medical', 'range': None, 'tools': []}
    today = clock.now().date()
    tools = []
    nutrition = any(key in value for key in ('proteina', 'comida', 'comi', 'caloria',
                                             'dieta', 'nutricion', 'alimento'))
    workout = any(key in value for key in ('entren', 'sesion', 'volumen', 'rutina', 'ejercicio'))
    if nutrition:
        tools.append({'name': 'nutrition_summary', 'arguments': {}})
    if workout:
        tools.append({'name': 'workout_summary', 'arguments': {}})
    for food in FOODS:
        if food in value:
            tools.append({'name': 'find_food', 'arguments': {'query': food}})
            break
    for exercise in EXERCISES:
        if exercise in value:
            tools.append({'name': 'find_exercise', 'arguments': {'query': exercise}})
            break
    if 'ano' in value:
        span = {'from': (today - timedelta(days=89)).isoformat(), 'to': today.isoformat()}
    elif nutrition:
        span = {'from': (today - timedelta(days=6)).isoformat(), 'to': today.isoformat()}
    elif workout:
        span = {'from': (today - timedelta(days=29)).isoformat(), 'to': today.isoformat()}
    else:
        span = None
    return {'safety': 'safe', 'refusal': None, 'range': span, 'tools': tools}


def _number(value) -> str:
    return f'{float(value):g}'


def _fake_answer(system: str, question: str = '') -> dict:
    try:
        context = json.loads(system) or {}
    except (TypeError, ValueError):
        context = {}
    if context.get('range_invalid'):
        return {'text': 'El rango solicitado no está disponible.', 'sources': []}
    facts = context.get('facts') or []
    sources = context.get('sources') or []
    names = context.get('names') or {}
    parts = []
    if facts:
        figures = '; '.join(
            f"{item['label']}: {_number(item['value'])}" + (f" {item['unit']}" if item.get('unit') else '')
            for item in facts)
        parts.append('He encontrado ' + figures + '.')
    if names.get('foods'):
        parts.append('Alimentos encontrados: ' + ', '.join(names['foods']) + '.')
    if names.get('exercises'):
        parts.append('Ejercicios encontrados: ' + ', '.join(names['exercises']) + '.')
    results = [item for item in context.get('data') or [] if isinstance(item, dict)]
    if any(item.get('tool') in ('find_food', 'find_exercise')
           and not (item.get('result') or {}).get('matched') for item in results):
        parts.append('No he encontrado coincidencias en esa búsqueda.')
    if not parts:
        parts.append('No hay datos en ese rango.')
    action = None
    requested = _normal(question)
    if any(word in requested for word in ('registra', 'anota', 'comi')):
        foods = names.get('foods') or []
        meal = next((label for label in ('Desayuno', 'Comida', 'Cena', 'Merienda')
                     if _normal(label) in requested), None)
        if foods:
            action = {'type': 'log_meal', 'date': context.get('today') if 'hoy' in requested else None,
                      'meal': meal, 'entries': [{'name': foods[0], 'quantity': 100, 'unit': 'g'}]}
            parts = ['Puedo preparar esta comida para que la revises.']
    elif 'rutina' in requested or 'crea' in requested:
        exercises = names.get('exercises') or []
        if exercises:
            action = {'type': 'create_routine', 'name': 'Nueva rutina',
                      'exercises': [{'name': exercises[0], 'sets': 3, 'reps': 10}]}
            parts = ['Puedo preparar una rutina para que la revises.']
    return {'text': ' '.join(parts), 'sources': sources, 'action': action}



def build_provider(config: AiConfig, transport: httpx.BaseTransport | None = None) -> Provider:
    return FakeProvider() if config.provider == 'fake' else RealProvider(config, transport)
