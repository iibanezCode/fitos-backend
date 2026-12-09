from dataclasses import dataclass
from app.ai.config import INVALID_CONFIGURATION, MISSING_API_KEY

QUOTA_EXHAUSTED = 'quota_exhausted'
INVALID_API_KEY = 'invalid_api_key'
PROVIDER_UNAVAILABLE = 'provider_unavailable'
PROVIDER_ERROR = 'provider_error'
MESSAGES = {
    MISSING_API_KEY: 'El asistente no está configurado.',
    INVALID_CONFIGURATION: 'La configuración del asistente no es válida.',
    QUOTA_EXHAUSTED: 'Se agotó la cuota del asistente.',
    INVALID_API_KEY: 'La clave del asistente no es válida.',
    PROVIDER_UNAVAILABLE: 'El asistente no está disponible.',
    PROVIDER_ERROR: 'El asistente no pudo responder.',
}


@dataclass(frozen=True)
class Degraded:
    code: str

    @property
    def message(self) -> str:
        return MESSAGES[self.code]
