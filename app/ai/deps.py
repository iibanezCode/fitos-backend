from fastapi import APIRouter, Depends
from app.ai.config import AiConfig, get_ai_config
from app.ai.provider import Provider, build_provider
from app.auth.deps import current_member
from app.errors import ApiError
from app.security.csrf import csrf_dependency


def require_assistant_enabled(config: AiConfig = Depends(get_ai_config)) -> None:
    if not config.enabled:
        raise ApiError(403, 'assistant_disabled')


def get_provider(config: AiConfig = Depends(get_ai_config)) -> Provider:
    return build_provider(config)


def assistant_router() -> APIRouter:
    return APIRouter(prefix='/api/ai', tags=['ai'], dependencies=[
        Depends(csrf_dependency), Depends(current_member), Depends(require_assistant_enabled)])
