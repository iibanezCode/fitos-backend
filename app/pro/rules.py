import re

SCOPES = ('training', 'nutrition', 'progress')
SPECIALTIES = ('trainer', 'nutritionist')
INVITATION_DAYS = 7
CLIENT_LIMIT = 20
MIN_PASSWORD = 12
EMAIL = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


def normalize_email(value):
    return value.strip().lower() if isinstance(value, str) else None


def valid_email(value):
    return value is not None and len(value) <= 320 and EMAIL.match(value) is not None


def parse_scopes(value):
    """A non-empty list of known scopes in canonical order, or None."""
    if not isinstance(value, list) or not value or any(not isinstance(v, str) for v in value):
        return None
    if any(v not in SCOPES for v in value):
        return None
    return [s for s in SCOPES if s in value]
