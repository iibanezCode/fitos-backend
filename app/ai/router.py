from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.ai.config import AiConfig, get_ai_config
from app.ai.conversations import (create_conversation, delete_conversation, owned,
                                  read_conversation, list_conversations)
from app.ai.deps import assistant_router, get_provider
from app.ai.schemas import (ConversationOut, CreatedOut, MessageIn, SummaryOut,
                            TurnDegraded, TurnOk)
from app.ai.service import run_turn
from app.ai.turn import release, try_acquire
from app.auth.deps import current_member
from app.db import get_db
from app.errors import ApiError
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api/ai', tags=['ai'], dependencies=[Depends(csrf_dependency)])

assistant = assistant_router()


class AiStatus(BaseModel):
    enabled: bool
    provider: Literal['real', 'fake']
    configured: bool


@router.get('/status')
def status(config: AiConfig = Depends(get_ai_config), member=Depends(current_member)) -> AiStatus:
    return AiStatus(enabled=config.enabled, provider=config.provider, configured=config.configured)


@assistant.post('/conversations', status_code=201, response_model=CreatedOut)
def create(member=Depends(current_member), db: Session = Depends(get_db)):
    return {'id': create_conversation(db, member)}


@assistant.get('/conversations', response_model=list[SummaryOut])
def index(member=Depends(current_member), db: Session = Depends(get_db)):
    return list_conversations(db, member)


@assistant.get('/conversations/{id}', response_model=ConversationOut)
def read(id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    return read_conversation(db, member, id)


@assistant.delete('/conversations/{id}', status_code=204)
def remove(id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    delete_conversation(db, member, id)
    return Response(status_code=204)


@assistant.post('/conversations/{id}/messages', response_model=TurnOk | TurnDegraded)
def send(id: str, body: MessageIn, member=Depends(current_member),
         db: Session = Depends(get_db), provider=Depends(get_provider)):
    text = body.text.strip()
    if not 1 <= len(text) <= 2000:
        raise ApiError(422, 'invalid_request')
    conversation = owned(db, member, id)
    if not try_acquire(conversation.id):
        raise ApiError(409, 'turn_in_progress')
    try:
        return run_turn(db, member, conversation, text, provider)
    finally:
        release(conversation.id)
