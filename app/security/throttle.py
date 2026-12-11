from collections import defaultdict, deque
from math import ceil
from app import clock

attempts = defaultdict(deque)
resends = {}
ip_hits = defaultdict(deque)
def reset():
    attempts.clear(); resends.clear(); ip_hits.clear()
def login_allowed(key):
    now = clock.now().timestamp()
    queue = attempts[key]
    while queue and queue[0] <= now - 60: queue.popleft()
    if len(queue) >= 5: return False
    queue.append(now)
    return True
def resend_wait(email):
    now = clock.now().timestamp()
    wait = ceil(resends.get(email, now - 60) + 60 - now)
    if wait > 0: return wait
    resends[email] = now
    return 0
def ip_wait(key, limit=60, window=60):
    """0 when the call is allowed (and counted); otherwise whole seconds until the oldest hit leaves the window."""
    now = clock.now().timestamp()
    queue = ip_hits[key]
    while queue and queue[0] <= now - window: queue.popleft()
    if len(queue) >= limit: return max(1, ceil(queue[0] + window - now))
    queue.append(now)
    return 0
