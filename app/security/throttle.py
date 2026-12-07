from collections import defaultdict, deque
from math import ceil
from app import clock

attempts = defaultdict(deque)
resends = {}
def reset():
    attempts.clear(); resends.clear()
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
