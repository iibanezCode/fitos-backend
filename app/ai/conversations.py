"""Conversation storage, serialisation and lifecycle helpers."""
from datetime import date, timezone
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app import clock
from app.ai.expiry import sweep
from app.errors import ApiError
from app.models import AiAction, AiConversation, AiMessage


def identifier(value) -> UUID:
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise ApiError(404, 'not_found')


def owned(db: Session, member, value) -> AiConversation:
    conversation = db.scalar(select(AiConversation).where(
        AiConversation.id == identifier(value), AiConversation.member_id == member.id))
    if conversation is None:
        raise ApiError(404, 'not_found')
    return conversation


def stamp(value) -> str | None:
    if value is None:
        return None
    return clock.aware(value).astimezone(timezone.utc).isoformat()


def serialize_action(action: AiAction | None) -> dict | None:
    if action is None:
        return None
    return {'id': str(action.id), 'type': action.type, 'status': action.status,
            'payload': action.payload or {}}


def serialize_message(message: AiMessage, action: AiAction | None = None) -> dict:
    span = None
    if message.range_from is not None and message.range_to is not None:
        span = {'from': message.range_from.isoformat(), 'to': message.range_to.isoformat()}
    return {'id': str(message.id), 'role': message.role, 'text': message.text,
            'range': span, 'facts': list(message.facts or []), 'sources': list(message.sources or []),
            'refusal': message.refusal, 'action': serialize_action(action)}


def append_turn(db: Session, conversation: AiConversation, user_text: str, answer: dict):
    """Persist a successful user/assistant pair and update the conversation title."""
    db.flush()
    last = db.scalar(select(func.max(AiMessage.position)).where(
        AiMessage.conversation_id == conversation.id))
    position = 0 if last is None else last + 1
    now = clock.now()
    span = answer.get('range')
    user = AiMessage(conversation_id=conversation.id, position=position, role='user',
                     text=user_text, facts=[], sources=[], created_at=now)
    assistant = AiMessage(conversation_id=conversation.id, position=position + 1, role='assistant',
                          text=answer['text'],
                          range_from=date.fromisoformat(span['from']) if span else None,
                          range_to=date.fromisoformat(span['to']) if span else None,
                          facts=list(answer.get('facts') or []),
                          sources=list(answer.get('sources') or []),
                          refusal=answer.get('refusal'), created_at=now)
    db.add_all([user, assistant])
    db.flush()
    action = answer.get('action')
    if action is not None:
        db.add(AiAction(conversation_id=conversation.id, message_id=assistant.id,
                        type=action['type'], status='pending',
                        payload=action.get('payload') or {}, created_at=now))
    if conversation.title is None:
        conversation.title = user_text[:60]
    conversation.last_message_at = now
    db.commit()
    return user, assistant


def list_conversations(db: Session, member) -> list[dict]:
    sweep(db, member)
    rows = db.scalars(select(AiConversation).where(
        AiConversation.member_id == member.id,
        AiConversation.last_message_at.is_not(None)).order_by(
        AiConversation.last_message_at.desc(), AiConversation.id.desc())).all()
    return [{'id': str(row.id), 'title': row.title, 'last_message_at': stamp(row.last_message_at)}
            for row in rows]


def create_conversation(db: Session, member) -> str:
    sweep(db, member)
    conversation = AiConversation(member_id=member.id, created_at=clock.now())
    db.add(conversation)
    db.commit()
    return str(conversation.id)


def read_conversation(db: Session, member, value) -> dict:
    conversation = owned(db, member, value)
    messages = db.scalars(select(AiMessage).where(
        AiMessage.conversation_id == conversation.id).order_by(
        AiMessage.position.asc(), AiMessage.id.asc())).all()
    actions = {row.message_id: row for row in db.scalars(select(AiAction).where(
        AiAction.conversation_id == conversation.id))}
    return {'id': str(conversation.id),
            'messages': [serialize_message(row, actions.get(row.id)) for row in messages]}


def delete_conversation(db: Session, member, value) -> None:
    conversation = owned(db, member, value)
    db.execute(delete(AiAction).where(AiAction.conversation_id == conversation.id))
    db.execute(delete(AiMessage).where(AiMessage.conversation_id == conversation.id))
    db.delete(conversation)
    db.commit()
