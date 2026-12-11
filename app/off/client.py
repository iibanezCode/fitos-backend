import json
import math
import threading
import time

import httpx

from app import clock
from app.errors import ApiError
from app.off.config import off_settings

RETRY_DELAY_SECONDS = 1
BACKOFF_BASE_SECONDS = 5
BACKOFF_MAX_SECONDS = 60
RATE_LIMIT_DEFAULT_SECONDS = 30
RATE_LIMIT_MAX_SECONDS = 300


class OffUnavailable(ApiError):
    def __init__(self, reason, retry_after_s):
        super().__init__(503, 'off_unavailable', reason=reason, retry_after_s=retry_after_s)
        self.headers = {'Retry-After': str(retry_after_s)}


class _Gate:
    """Process-wide backoff state; times come from the application clock."""

    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.failures = 0
        self.blocked_until = None
        self.reason = None

    def remaining(self):
        if self.blocked_until is None:
            return 0
        return max(0, (self.blocked_until - clock.now()).total_seconds())


gate = _Gate()


def reset():
    with gate.lock:
        gate.reset()


def get_transport():
    """None in production; tests replace it with a simulated transport."""
    return None


def sleep(seconds):
    time.sleep(seconds)


def _block(seconds, reason):
    from datetime import timedelta
    gate.blocked_until = clock.now() + timedelta(seconds=seconds)
    gate.reason = reason


def _unavailable():
    return OffUnavailable(gate.reason, max(1, math.ceil(gate.remaining())))


def _retry_after(value):
    try:
        seconds = int(str(value).strip())
    except (TypeError, ValueError):
        return RATE_LIMIT_DEFAULT_SECONDS
    if seconds < 1:
        return RATE_LIMIT_DEFAULT_SECONDS
    return min(seconds, RATE_LIMIT_MAX_SECONDS)


class _Failure(Exception):
    def __init__(self, reason, retry):
        self.reason, self.retry = reason, retry


def _attempt(path, params, config, validate=None):
    deadline = time.monotonic() + config['timeout']
    headers = {'User-Agent': config['user_agent'], 'Accept': 'application/json'}
    try:
        with httpx.Client(timeout=httpx.Timeout(config['timeout']), transport=get_transport(),
                          follow_redirects=False, trust_env=False) as client:
            with client.stream('GET', config['base_url'] + path, params=params, headers=headers) as response:
                chunks = []
                for chunk in response.iter_bytes():
                    chunks.append(chunk)
                    if time.monotonic() > deadline:
                        raise httpx.ReadTimeout('attempt deadline exceeded')
                status = response.status_code
                retry_after = response.headers.get('retry-after')
                body = b''.join(chunks)
    except httpx.TimeoutException:
        raise _Failure('timeout', True)
    except httpx.TransportError:
        raise _Failure('timeout', True)
    if status == 429:
        raise _Failure('rate_limited', False) from _RateLimited(retry_after)
    if status >= 500:
        raise _Failure('error', True)
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise _Failure('error', False)
    if status == 200 and validate is not None and not validate(data):
        raise _Failure('error', False)
    if status == 404 and data.get('status') != 0:
        raise _Failure('error', False)
    if status != 200 and status != 404:
        raise _Failure('error', False)
    return data


class _RateLimited(Exception):
    def __init__(self, retry_after):
        self.retry_after = retry_after


def fetch_json(path, params=None, validate=None):
    """GET one OFF document with the gate, one retry and backoff; returns the JSON object."""
    config = off_settings()
    with gate.lock:
        if gate.remaining() > 0:
            raise _unavailable()
    failure = None
    for attempt in (1, 2):
        try:
            data = _attempt(path, params, config, validate)
        except _Failure as error:
            failure = error
            if not error.retry or attempt == 2:
                break
            sleep(RETRY_DELAY_SECONDS)
            continue
        with gate.lock:
            gate.reset()
        return data
    with gate.lock:
        if failure.reason == 'rate_limited':
            seconds = _retry_after(failure.__cause__.retry_after)
        else:
            gate.failures += 1
            seconds = min(BACKOFF_BASE_SECONDS * 2 ** (gate.failures - 1), BACKOFF_MAX_SECONDS)
        _block(seconds, failure.reason)
        raise _unavailable()
