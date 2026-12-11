import os

DEFAULT_BASE_URL = 'https://world.openfoodfacts.org'
DEFAULT_USER_AGENT = 'FitOS/0.1 (self-hosted; Open Food Facts client)'
DEFAULT_TIMEOUT_SECONDS = 5.0


def off_settings():
    """Read the OFF settings from the environment on every call."""
    try:
        timeout = float(os.getenv('FITOS_OFF_TIMEOUT_SECONDS', ''))
        if not timeout > 0:
            raise ValueError
    except ValueError:
        timeout = DEFAULT_TIMEOUT_SECONDS
    return {
        'base_url': (os.getenv('FITOS_OFF_BASE_URL') or DEFAULT_BASE_URL).rstrip('/'),
        'user_agent': os.getenv('FITOS_OFF_USER_AGENT') or DEFAULT_USER_AGENT,
        'timeout': timeout,
    }
