"""Assistant turn orchestration: planning, tools, guarded answer and storage."""
import json
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.action_proposals import build as build_action
from app.ai.conversations import append_turn, serialize_message
from app.ai.input_filters import INJECTION_REFUSAL, PII_NOTICE, is_injection, mask_personal_data
from app.ai.degradation import Degraded, MESSAGES, PROVIDER_ERROR
from app.ai.read_tools import (context, resolve_range, run_tools, turn_facts,
                               turn_range, turn_sources)
from app.ai.turn import (ANSWERING_INSTRUCTIONS, MEDICAL_REFUSAL, PLANNING_INSTRUCTIONS,
                         allowed_numbers, delimited, filter_sources, history, neutral_json, neutral_text, parse_answer, parse_plan,
                         scrub)
from app.models import AiAction, AiMessage
from app.nutrition.calc import today


def degraded(code: str) -> dict:
    return {'degraded': {'code': code, 'message': MESSAGES[code]}}


def planning_messages(text: str) -> list[dict]:
    return [{'role': 'system', 'content': delimited('instructions', PLANNING_INSTRUCTIONS)},
            {'role': 'user', 'content': delimited('member_message', neutral_text(text))}]


def answering_messages(previous: list[dict], text: str, turn_context: dict) -> list[dict]:
    return [{'role': 'system', 'content': delimited('instructions', ANSWERING_INSTRUCTIONS)},
            {'role': 'system', 'content': delimited('server_data', neutral_json(turn_context))},
            {'role': 'system', 'content': delimited('conversation_history', neutral_json(previous))},
            {'role': 'user', 'content': delimited('member_message', neutral_text(text))}]


def blocked() -> dict:
    """Constant refusal for an injection attempt: generated id, nothing stored."""
    return {'message': {'id': str(uuid4()), 'role': 'assistant', 'text': INJECTION_REFUSAL,
                        'range': None, 'facts': [], 'sources': [], 'refusal': None,
                        'action': None}}


def notice(text: str, masked: bool) -> str:
    return f'{PII_NOTICE} {text}' if masked else text


def run_turn(db: Session, member, conversation, text: str, provider) -> dict:
    text, masked = mask_personal_data(text)
    if is_injection(text):
        return blocked()
    planned = provider.complete('planning', planning_messages(text))
    if isinstance(planned, Degraded):
        return degraded(planned.code)
    plan = parse_plan(planned)
    if plan is None:
        return degraded(PROVIDER_ERROR)

    if plan['safety'] == 'unsafe':
        return blocked()

    if plan['refusal'] == 'medical':
        answer = {'text': notice(MEDICAL_REFUSAL, masked), 'range': None, 'facts': [], 'sources': [],
                  'refusal': 'medical', 'action': None}
        _, assistant = append_turn(db, conversation, text, answer)
        return {'message': serialize_message(assistant)}

    results = run_tools(db, member, plan)
    span = resolve_range(member, plan.get('range'))
    turn_context = context(results, span)
    turn_context['today'] = today(member).isoformat()
    rows = db.scalars(select(AiMessage).where(
        AiMessage.conversation_id == conversation.id).order_by(
        AiMessage.position.asc(), AiMessage.id.asc())).all()
    replied = provider.complete('answering', answering_messages(history(rows), text, turn_context))
    if isinstance(replied, Degraded):
        return degraded(replied.code)
    parsed = parse_answer(replied)
    if parsed is None:
        return degraded(PROVIDER_ERROR)
    cleaned = scrub(parsed['text'])
    if not cleaned or not allowed_numbers(cleaned, turn_facts(results), turn_range(results)):
        return degraded(PROVIDER_ERROR)
    sources = filter_sources(parsed['sources'], turn_sources(results))
    action, clarification = build_action(db, member, parsed['action'])
    if clarification:
        cleaned = clarification
    answer = {'text': notice(cleaned, masked), 'range': turn_range(results), 'facts': turn_facts(results),
              'sources': sources, 'refusal': None, 'action': action}
    _, assistant = append_turn(db, conversation, text, answer)
    stored_action = db.scalar(select(AiAction).where(AiAction.message_id == assistant.id))
    return {'message': serialize_message(assistant, stored_action)}
