"""Private action lookup and one-way terminal transitions."""
from sqlalchemy import select, update

from app.ai.conversations import identifier, serialize_action
from app.errors import ApiError
from app.models import AiAction, AiConversation


def owned_action(db, member, value):
    row = db.scalar(select(AiAction).join(
        AiConversation, AiConversation.id == AiAction.conversation_id).where(
        AiAction.id == identifier(value), AiConversation.member_id == member.id))
    if row is None:
        raise ApiError(404, 'not_found')
    return row


def read_action(db, member, value):
    return serialize_action(owned_action(db, member, value))


def resolve_action(db, member, value, status):
    row = owned_action(db, member, value)
    changed = db.execute(update(AiAction).where(
        AiAction.id == row.id, AiAction.status == 'pending').values(status=status))
    if changed.rowcount != 1:
        db.rollback()
        raise ApiError(409, 'already_resolved')
    db.commit()
