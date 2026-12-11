"""Shared 24-hour cache of found Open Food Facts products (public data of no member)."""
import json
from datetime import timedelta

from sqlalchemy.exc import IntegrityError

from app import clock
from app.models import OffProductCache

TTL = timedelta(hours=24)


def get_fresh(db, code):
    """The cached raw product if it is younger than 24 hours, else None."""
    entry = db.get(OffProductCache, code)
    if entry is None:
        return None
    age = clock.now() - clock.aware(entry.fetched_at)
    if timedelta(0) <= age < TTL:
        return entry.product
    return None


def store(db, code, raw):
    """Upsert a found product; a product that cannot be stored as JSON is simply not cached."""
    try:
        product = json.loads(json.dumps(raw, allow_nan=False))
    except ValueError:
        return
    now = clock.now()
    for _ in range(2):
        entry = db.get(OffProductCache, code)
        if entry is None:
            db.add(OffProductCache(code=code, product=product, fetched_at=now))
        else:
            entry.product, entry.fetched_at = product, now
        try:
            db.commit()
            return
        except IntegrityError:
            db.rollback()
