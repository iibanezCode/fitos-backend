"""Expiry sweep: hard delete conversations 90 days after their last message."""
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import clock
from app.models import AiAction, AiConversation, AiExpiryAudit, AiMessage

EXPIRY_DAYS = 90
EXPIRED_CODE = 'expired_after_90_days'


def sweep(db: Session, member=None) -> int:
    now = clock.now()
    limit = now - timedelta(days=EXPIRY_DAYS)
    query = select(AiConversation).where(
        AiConversation.last_message_at.is_not(None), AiConversation.last_message_at < limit)
    if member is not None:
        query = query.where(AiConversation.member_id == member.id)
    rows = db.scalars(query.order_by(AiConversation.id)).all()
    if not rows:
        return 0
    identities = [row.id for row in rows]
    db.execute(delete(AiAction).where(AiAction.conversation_id.in_(identities))
               .execution_options(synchronize_session=False))
    db.execute(delete(AiMessage).where(AiMessage.conversation_id.in_(identities))
               .execution_options(synchronize_session=False))
    for row in rows:
        db.add(AiExpiryAudit(conversation_id=str(row.id), expired_at=now, code=EXPIRED_CODE))
        db.delete(row)
    db.commit()
    return len(rows)
