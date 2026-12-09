from typing import Literal
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from app.ai.config import AiConfig, get_ai_config
from app.auth.deps import current_member
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api/ai', tags=['ai'], dependencies=[Depends(csrf_dependency)])


class AiStatus(BaseModel):
    enabled: bool
    provider: Literal['real', 'fake']
    configured: bool


@router.get('/status')
def status(config: AiConfig = Depends(get_ai_config), member=Depends(current_member)) -> AiStatus:
    return AiStatus(enabled=config.enabled, provider=config.provider, configured=config.configured)
