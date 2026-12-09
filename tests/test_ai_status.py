import httpx
import socket
from fastapi import Depends
from app.ai.config import load_config
from app.ai.deps import assistant_router, get_provider, require_assistant_enabled
from app.ai.provider import ProviderOk, build_provider
from app.main import app
from tests.test_rtn import member_client, headers


def test_status_reports_the_state_without_the_key(member_client, client_factory, monkeypatch, caplog):
    monkeypatch.setenv('FITOS_AI_PROVIDER', 'real')
    monkeypatch.setenv('DEVEXPERT_API_KEY', 'unique-secret-key')
    for flag, enabled in (('true', True), ('false', False)):
        monkeypatch.setenv('FITOS_AI_ASSISTANT_ENABLED', flag)
        response = member_client.get('/api/ai/status')
        assert response.status_code == 200 and response.json() == {'enabled': enabled, 'provider': 'real', 'configured': True}
        assert 'unique-secret-key' not in response.text + str(response.headers) + caplog.text
    assert client_factory().get('/api/ai/status').status_code == 401


def test_the_fake_provider_needs_no_key(member_client, monkeypatch):
    monkeypatch.setenv('FITOS_AI_ASSISTANT_ENABLED', 'true')
    monkeypatch.setenv('FITOS_AI_PROVIDER', 'fake')
    monkeypatch.delenv('DEVEXPERT_API_KEY', raising=False)
    response = member_client.get('/api/ai/status')
    assert response.status_code == 200 and response.json() == {'enabled': True, 'provider': 'fake', 'configured': True}
    def fail(*args, **kwargs):
        raise AssertionError('network called')
    monkeypatch.setattr(socket.socket, 'connect', fail)
    monkeypatch.setattr(httpx.Client, 'send', fail)
    result = build_provider(load_config({'FITOS_AI_PROVIDER': 'fake'})).complete('answering', [{'role': 'user', 'content': 'hello'}])
    assert isinstance(result, ProviderOk) and result.text


def _ai_routes(routes):
    for route in routes:
        candidates = route.effective_candidates() if hasattr(route, 'effective_candidates') else [route]
        for candidate in candidates:
            if getattr(candidate, 'path', None):
                yield candidate
            elif hasattr(candidate, 'routes'):
                yield from _ai_routes(candidate.routes)


def _has_flag(route):
    def scan(dependant):
        return dependant.call is require_assistant_enabled or any(scan(child) for child in dependant.dependencies)
    return scan(route.dependant)


def test_with_the_flag_off_every_assistant_route_is_refused(member_client, client_factory, monkeypatch):
    probe = assistant_router()
    calls = []
    def provider():
        calls.append(True)
    @probe.get('/probe')
    def get_probe(p=Depends(get_provider)):
        return {'ok': True}
    @probe.post('/probe')
    def post_probe(p=Depends(get_provider)):
        return {'ok': True}
    saved = list(app.router.routes)
    app.dependency_overrides[get_provider] = provider
    try:
        app.include_router(probe)
        monkeypatch.setenv('FITOS_AI_ASSISTANT_ENABLED', 'false')
        response = member_client.get('/api/ai/probe')
        assert response.status_code == 403 and response.json() == {'error': {'code': 'assistant_disabled'}}
        assert client_factory().get('/api/ai/probe').status_code == 401
        assert member_client.post('/api/ai/probe', headers={'Origin': 'https://evil.example'}).json() == {'error': {'code': 'csrf_failed'}}
        assert client_factory().post('/api/ai/probe').status_code == 401
        assert member_client.post('/api/ai/probe', headers=headers(member_client)).json() == {'error': {'code': 'assistant_disabled'}}
        assert not calls
        routes = [r for r in _ai_routes(app.router.routes) if r.path.startswith('/api/ai/') and r.path != '/api/ai/status']
        assert any(r.path == '/api/ai/probe' for r in routes)
        assert all(_has_flag(r) for r in routes)
        monkeypatch.setenv('FITOS_AI_ASSISTANT_ENABLED', 'true')
        assert member_client.get('/api/ai/probe').status_code == 200
        assert len(calls) == 1
    finally:
        app.router.routes[:] = saved
        app.dependency_overrides.pop(get_provider, None)
