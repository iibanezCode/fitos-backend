import io
import logging
import httpx
import pytest
from app.ai.config import load_config
from app.ai.degradation import Degraded, MESSAGES
from app.ai.provider import RealProvider, ProviderOk, configure_usage_logging


def config(**kw):
    return load_config({'DEVEXPERT_API_KEY': 'secret', 'DEVEXPERT_BASE_URL': 'https://host/v1/', **kw})


def test_each_provider_failure_maps_to_its_code():
    cases = [(429, 'quota_exhausted'), (401, 'invalid_api_key'), (403, 'invalid_api_key'), (408, 'provider_unavailable'), (500, 'provider_unavailable'), (503, 'provider_unavailable'), (400, 'provider_error'), (404, 'provider_error'), (302, 'provider_error')]
    for status, expected in cases:
        calls = []
        def handler(request):
            calls.append(request)
            return httpx.Response(status, text='private response body')
        result = RealProvider(config(), httpx.MockTransport(handler)).complete('planning', [{'role': 'user', 'content': 'private prompt'}])
        assert isinstance(result, Degraded) and (result.code, result.message) == (expected, MESSAGES[expected])
        assert len(calls) == 1 and 'private' not in repr(result) and 'secret' not in repr(result)
    for body in ('not json', '{}', '{"choices":[]}', '{"choices":[{"message":{"content":" "}}]}', '{"choices":[{"message":{"content":3}}]}'):
        calls = []
        def handler(request):
            calls.append(request)
            return httpx.Response(200, text=body)
        result = RealProvider(config(), httpx.MockTransport(handler)).complete('answering', [])
        assert isinstance(result, Degraded) and result.code == 'provider_error' and len(calls) == 1
    for error, expected in ((httpx.ConnectError('private'), 'provider_unavailable'), (httpx.ReadError('private'), 'provider_unavailable'), (httpx.ReadTimeout('private'), 'provider_unavailable'), (RuntimeError('private'), 'provider_error')):
        calls = []
        def handler(request):
            calls.append(request)
            raise error
        result = RealProvider(config(), httpx.MockTransport(handler)).complete('planning', [])
        assert isinstance(result, Degraded) and result.code == expected and len(calls) == 1


def test_the_provider_makes_no_call_without_a_usable_configuration():
    calls = []
    def handler(request):
        calls.append(request)
        raise AssertionError('network called')
    for env, expected in (({}, 'missing_api_key'), ({'DEVEXPERT_API_KEY': ' '}, 'missing_api_key'), ({'DEVEXPERT_API_KEY': 'valid', 'DEVEXPERT_CHAT_MODEL': ''}, 'invalid_configuration')):
        provider = RealProvider(load_config(env), httpx.MockTransport(handler))
        result = provider.complete('planning', [])
        assert isinstance(result, Degraded) and (result.code, result.message) == (expected, MESSAGES[expected])
        with pytest.raises(ValueError):
            provider.complete('bad', [])
    assert not calls


def test_the_usage_logger_has_a_handler_only_when_nothing_else_does():
    root = logging.getLogger()
    ai = logging.getLogger('fitos.ai')
    old_root, old_ai, old_level, old_propagate = root.handlers[:], ai.handlers[:], ai.level, ai.propagate
    try:
        root.handlers[:] = []
        ai.handlers[:] = []
        configure_usage_logging()
        assert len(ai.handlers) == 1 and isinstance(ai.handlers[0], logging.StreamHandler) and ai.level == logging.INFO
        configure_usage_logging()
        assert len(ai.handlers) == 1
        stream = io.StringIO()
        ai.handlers[0].setStream(stream)
        ai.info('operation=planning provider=real outcome=ok')
        assert 'operation=planning provider=real outcome=ok' in stream.getvalue()
        ai.handlers[:] = []
        root.addHandler(logging.NullHandler())
        configure_usage_logging()
        assert not ai.handlers
    finally:
        root.handlers[:] = old_root
        ai.handlers[:] = old_ai
        ai.setLevel(old_level)
        ai.propagate = old_propagate


def test_a_call_is_made_once_with_its_timeout_and_logs_usage_without_content(caplog, monkeypatch):
    calls = []
    init = httpx.Client.__init__
    kwargs = []
    def spy(self, *args, **kw):
        kwargs.append(kw)
        return init(self, *args, **kw)
    monkeypatch.setattr(httpx.Client, '__init__', spy)
    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={'choices': [{'message': {'content': 'private answer'}}], 'usage': {'prompt_tokens': 2, 'completion_tokens': 3}})
    with caplog.at_level(logging.INFO):
        result = RealProvider(config(DEVEXPERT_API_KEY='secret\n'), httpx.MockTransport(handler)).complete('planning', [{'role': 'user', 'content': 'private prompt'}])
    assert result == ProviderOk('private answer', 2, 3) and len(calls) == 1
    assert str(calls[0].url) == 'https://host/v1/chat/completions'
    assert calls[0].headers['Authorization'] == 'Bearer secret'
    assert kwargs[-1]['trust_env'] is False and kwargs[-1]['follow_redirects'] is False
    assert kwargs[-1]['timeout'].connect == kwargs[-1]['timeout'].read == kwargs[-1]['timeout'].write == kwargs[-1]['timeout'].pool == 15
    records = '\n'.join(record.getMessage() for record in caplog.records)
    assert 'operation=planning' in records and 'outcome=ok' in records
    assert not any(word in records for word in ('secret', 'private', 'https://host'))

    with caplog.at_level(logging.INFO):
        answer = RealProvider(config(FITOS_AI_ANSWERING_TIMEOUT_SECONDS='7'), httpx.MockTransport(handler)).complete('answering', [])
        planned = RealProvider(config(FITOS_AI_PLANNING_TIMEOUT_SECONDS='3'), httpx.MockTransport(handler)).complete('planning', [])
    assert isinstance(answer, ProviderOk) and isinstance(planned, ProviderOk)
    assert len(calls) == 3
    assert kwargs[-2]['timeout'].connect == kwargs[-2]['timeout'].read == kwargs[-2]['timeout'].write == kwargs[-2]['timeout'].pool == 7
    assert kwargs[-1]['timeout'].connect == kwargs[-1]['timeout'].read == kwargs[-1]['timeout'].write == kwargs[-1]['timeout'].pool == 3
    for bad_token in ('private-token-string', True, -1, 10_000_001):
        def invalid_usage(request):
            return httpx.Response(200, json={'choices': [{'message': {'content': 'private answer'}}],
                                             'usage': {'prompt_tokens': bad_token, 'completion_tokens': bad_token}})
        with caplog.at_level(logging.INFO):
            result = RealProvider(config(), httpx.MockTransport(invalid_usage)).complete('answering', [])
        assert result == ProviderOk('private answer', None, None)
    records = '\n'.join(record.getMessage() for record in caplog.records)
    assert 'prompt_tokens=None completion_tokens=None' in records
    assert not any(word in records for word in ('private-token-string', 'private answer', 'secret', 'https://host'))
