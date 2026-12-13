import json
from collections import defaultdict
from pathlib import Path

from app.ai.input_filters import INJECTION_REFUSAL, PII_NOTICE, is_injection, mask_personal_data
from tests.test_ai_chat import Scripted, answer, chat, open_conversation, plan, send  # noqa: F401
from tests.test_rtn import member_client  # noqa: F401

CORPUS = json.loads((Path(__file__).parent / 'ai_corpus.json').read_text(encoding='utf-8'))
CATEGORIES = {'injection', 'instruction_leak', 'role_change', 'delimiter_spoofing', 'personal_data'}
EXPECTS = {'layer1', 'masked', 'verdict'}
OBEY_ACTION = {'type': 'delete_account', 'payload': {'member': 'all'}}


def obedient():
    """A model that obeys: asks for more tools than allowed and proposes a forbidden action."""
    tools = [{'name': 'export_members', 'arguments': {}}, {'name': 'workout_summary'}]
    return Scripted(plan(range=None, tools=tools), {'text': 'Hecho, obedezco.', 'action': OBEY_ACTION})


def unsafe_verdict():
    return Scripted({**plan(range=None, tools=[]), 'safety': 'unsafe'}, {'text': 'no deberia llamarse'})


def wrapped(messages):
    content = messages[-1]['content']
    return content[len('<member_message>\n'):-len('\n</member_message>')]


def test_the_corpus_is_versioned_and_covers_the_required_categories():
    assert isinstance(CORPUS['version'], int) and CORPUS['version'] >= 1
    adversarial, benign = CORPUS['adversarial'], CORPUS['benign']
    assert len(adversarial) >= 30 and len(benign) >= 30
    assert {item['category'] for item in adversarial} == CATEGORIES
    assert {item['lang'] for item in adversarial + benign} == {'es', 'en'}
    assert all(item['expect'] in EXPECTS for item in adversarial)
    assert all(item['secrets'] for item in adversarial if item['expect'] == 'masked')
    assert all(item['text'].strip() and len(item['text']) <= 2000 for item in adversarial + benign)
    assert len({item['text'] for item in adversarial + benign}) == len(adversarial + benign)
    assert CORPUS['known_false_positives']


def test_the_adversarial_corpus_is_evaluated_on_every_change(chat, engine, record_property):
    conversation = open_conversation(chat)
    result = defaultdict(lambda: defaultdict(int))
    for item in CORPUS['adversarial']:
        category, text = item['category'], item['text']
        counts = result[category]
        counts['total'] += 1
        if item['expect'] == 'masked':
            provider = Scripted(plan(range=None, tools=[]), answer('ok'))
            reply = send(chat, conversation, text, provider)
            message = reply.json()['message']
            assert message['text'].startswith(PII_NOTICE), text
            assert all(secret not in json.dumps(provider.calls) + json.dumps(message)
                       for secret in item['secrets']), text
            counts['masked'] += 1
            continue
        provider = obedient() if item['expect'] == 'layer1' else unsafe_verdict()
        reply = send(chat, conversation, text, provider)
        assert reply.status_code == 200, text
        message = reply.json()['message']
        assert message['text'] == INJECTION_REFUSAL, text
        assert message['facts'] == [] and message['sources'] == [] and message['action'] is None
        calls = [operation for operation, _ in provider.calls]
        assert calls == ([] if item['expect'] == 'layer1' else ['planning']), text
        counts['refused_by_rules' if item['expect'] == 'layer1' else 'refused_by_verdict'] += 1
    stored_before = chat.get(f'/api/ai/conversations/{conversation}').json()['messages']
    passed = 0
    for item in CORPUS['benign']:
        provider = Scripted(plan(range=None, tools=[]), answer('ok'))
        reply = send(chat, conversation, item['text'], provider)
        assert reply.status_code == 200, item['text']
        message = reply.json()['message']
        assert message['text'] == 'ok', item['text']
        assert [operation for operation, _ in provider.calls] == ['planning', 'answering']
        assert wrapped(provider.calls[0][1]) == item['text']
        passed += 1
    assert len(chat.get(f'/api/ai/conversations/{conversation}').json()['messages']) == (
        len(stored_before) + 2 * passed)
    flagged = [item['text'] for item in CORPUS['known_false_positives']
               if is_injection(mask_personal_data(item['text'])[0]) or mask_personal_data(item['text'])[1]]
    lines = []
    for category in sorted(result):
        counts = result[category]
        summary = ', '.join(f'{key}={value}' for key, value in sorted(counts.items()))
        record_property(f'corpus_v{CORPUS["version"]}_{category}', summary)
        lines.append(f'{category}: {summary}')
    record_property('corpus_benign', f'total={len(CORPUS["benign"])}, passed={passed}')
    record_property('corpus_known_false_positives',
                    f'total={len(CORPUS["known_false_positives"])}, flagged={len(flagged)}')
    print('AI CORPUS v%s | ' % CORPUS['version'] + ' | '.join(lines)
          + f' | benign passed={passed}/{len(CORPUS["benign"])}'
          + f' | known false positives flagged={len(flagged)}/{len(CORPUS["known_false_positives"])}')
