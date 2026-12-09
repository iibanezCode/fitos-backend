from dataclasses import dataclass
import logging
import time
from typing import Protocol

import httpx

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
    def __init__(self):
        self.calls: list[tuple[str, list[dict]]] = []

    def complete(self, operation: str, messages: list[dict]) -> ProviderOk:
        if operation not in ('planning', 'answering'):
            raise ValueError('invalid operation')
        self.calls.append((operation, messages))
        LOGGER.info('operation=%s provider=fake model=chat latency_ms=0 prompt_tokens=None completion_tokens=None outcome=ok', operation)
        return ProviderOk('Esta es una respuesta de prueba.')


def build_provider(config: AiConfig, transport: httpx.BaseTransport | None = None) -> Provider:
    return FakeProvider() if config.provider == 'fake' else RealProvider(config, transport)
