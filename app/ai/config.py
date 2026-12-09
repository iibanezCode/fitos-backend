from dataclasses import dataclass, field
import math
import os
from typing import Mapping
from urllib.parse import urlsplit

MISSING_API_KEY = 'missing_api_key'
INVALID_CONFIGURATION = 'invalid_configuration'
DEFAULT_URL = 'https://inference.devexpert.io/v1'


@dataclass(frozen=True)
class AiConfig:
    enabled: bool
    provider: str
    configured: bool
    failure: str | None
    base_url: str = field(default=DEFAULT_URL, repr=False)
    model: str = field(default='chat', repr=False)
    planning_timeout: float = 15
    answering_timeout: float = 30
    _api_key: str = field(default='', repr=False, compare=False)

    @property
    def has_api_key(self) -> bool:
        return bool(self._api_key)

    def api_key(self) -> str:
        return self._api_key


def _timeout(raw: str, default: float) -> tuple[float, bool]:
    if not raw.strip():
        return default, True
    try:
        value = float(raw.strip())
    except ValueError:
        return default, False
    return value, math.isfinite(value) and 0 < value <= 120


def _valid_url(value: str) -> bool:
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value) or '?' in value or '#' in value:
        return False
    try:
        parsed = urlsplit(value)
        return (parsed.scheme in ('http', 'https') and bool(parsed.hostname)
                and '@' not in parsed.netloc and parsed.port != 0)
    except ValueError:
        return False


def load_config(env: Mapping[str, str]) -> AiConfig:
    enabled = env.get('FITOS_AI_ASSISTANT_ENABLED', '').strip().lower() == 'true'
    selected = env.get('FITOS_AI_PROVIDER', '').strip().lower() or 'real'
    provider = selected if selected in ('real', 'fake') else 'real'
    if selected == 'fake':
        return AiConfig(enabled, 'fake', True, None)
    url = (env.get('DEVEXPERT_BASE_URL', '').strip() or DEFAULT_URL).rstrip('/')
    model = env.get('DEVEXPERT_CHAT_MODEL', 'chat').strip()
    key = env.get('DEVEXPERT_API_KEY', '').strip()
    planning, p_ok = _timeout(env.get('FITOS_AI_PLANNING_TIMEOUT_SECONDS', ''), 15)
    answering, a_ok = _timeout(env.get('FITOS_AI_ANSWERING_TIMEOUT_SECONDS', ''), 30)
    valid_key = all(33 <= ord(c) <= 126 for c in key)
    valid_model = bool(model) and not any(c.isspace() or ord(c) < 33 or ord(c) == 127 for c in model)
    invalid = selected != 'real' or not _valid_url(url) or not valid_model or not p_ok or not a_ok or not valid_key
    failure = INVALID_CONFIGURATION if invalid else MISSING_API_KEY if not key else None
    return AiConfig(enabled, provider, failure is None, failure, url, model, planning, answering, key)


def get_ai_config() -> AiConfig:
    return load_config(os.environ)
