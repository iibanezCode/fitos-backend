import hashlib
from pathlib import Path
import yaml
from app.main import app


def test_the_lock_pins_the_ai_contract():
    root = Path(__file__).resolve().parents[1]
    entry = yaml.safe_load((root / 'contracts.lock').read_text())['entries']['ai-api.md']
    assert entry == {'revision': '19c3d8847268b7c7b061ee58b07c51a39e4775cf', 'sha256': 'd0273d4ab3602987db491aceca6b7e28519115541504aa2e97dfc9ee5d69a8f5'}
    assert hashlib.sha256((root / 'contracts/ai-api.md').read_bytes()).hexdigest() == entry['sha256']


def test_openapi_describes_the_ai_status_route():
    schema = app.openapi()
    response = schema['paths']['/api/ai/status']['get']['responses']['200']
    name = response['content']['application/json']['schema']['$ref'].split('/')[-1]
    fields = schema['components']['schemas'][name]['properties']
    assert set(fields) == {'enabled', 'provider', 'configured'}


def resolve(schema, node):
    while '$ref' in node:
        node = schema['components']['schemas'][node['$ref'].split('/')[-1]]
    return node


def test_openapi_describes_the_assistant_routes():
    schema = app.openapi()
    paths = schema['paths']

    assert paths['/api/ai/status']['get']['responses']['200']
    collection = paths['/api/ai/conversations']
    created = collection['post']['responses']['201']['content']['application/json']['schema']
    assert set(resolve(schema, created)['properties']) == {'id'}
    listed = collection['get']['responses']['200']['content']['application/json']['schema']
    summary = resolve(schema, listed['items'])
    assert set(summary['properties']) == {'id', 'title', 'last_message_at'}

    one = paths['/api/ai/conversations/{id}']
    read = resolve(schema, one['get']['responses']['200']['content']['application/json']['schema'])
    assert set(read['properties']) == {'id', 'messages'}
    message = resolve(schema, read['properties']['messages']['items'])
    assert set(message['properties']) == {'id', 'role', 'text', 'range', 'facts',
                                          'sources', 'refusal', 'action'}
    assert message['properties']['range']['anyOf'][0]['$ref'].endswith('RangeOut')
    assert message['properties']['facts']['items']['$ref'].endswith('FactOut')
    assert '204' in one['delete']['responses']

    messages = paths['/api/ai/conversations/{id}/messages']['post']
    body = resolve(schema, messages['requestBody']['content']['application/json']['schema'])
    assert set(body['properties']) == {'text'}
    success = messages['responses']['200']['content']['application/json']['schema']
    variants = [resolve(schema, item) for item in success['anyOf']]
    assert [set(variant['properties']) for variant in variants] == [{'message'}, {'degraded'}]
    degraded = resolve(schema, variants[1]['properties']['degraded'])
    assert set(degraded['properties']) == {'code', 'message'}


def test_openapi_describes_action_read_and_resolution():
    schema = app.openapi()
    paths = schema['paths']
    one = paths['/api/ai/actions/{id}']['get']
    action = resolve(schema, one['responses']['200']['content']['application/json']['schema'])
    assert set(action['properties']) == {'id', 'type', 'status', 'payload'}
    assert '204' in paths['/api/ai/actions/{id}/discard']['post']['responses']
    accepted = paths['/api/ai/actions/{id}/accepted']['post']
    body = resolve(schema, accepted['requestBody']['content']['application/json']['schema'])
    assert set(body['properties']) == {'resource_id'}
    assert '204' in accepted['responses']
