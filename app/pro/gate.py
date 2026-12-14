from app.config import settings
from app.errors import ApiError


def gate():
    """First dependency of every professional router: the same safe 404 while the flag is off."""
    if not settings.professional_enabled:
        raise ApiError(404, 'not_found')
