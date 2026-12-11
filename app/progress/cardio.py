from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select

from app.history.service import rounded, visible
from app.models import WorkoutCardioEntry, WorkoutSession
from app.progress import streak
from app.progress.records import WEEKS, local_date, window_start


def total(values):
    """Sum of the present values, or None when there is nothing to add: a missing figure is never zero."""
    present = [value for value in values if value is not None]
    return sum(present) if present else None


def cardio_progress(db, member):
    first, zone = window_start(member)
    weeks = {first + timedelta(weeks=index): dict(sessions=0, durations=[], distances=[])
             for index in range(WEEKS)}
    rows = db.execute(
        select(WorkoutSession, WorkoutCardioEntry.duration_s, WorkoutCardioEntry.distance_km)
        .outerjoin(WorkoutCardioEntry, WorkoutCardioEntry.session_id == WorkoutSession.id)
        .where(WorkoutSession.member_id == member.id, WorkoutSession.kind == 'cardio', *visible())
        .order_by(WorkoutSession.started_at, WorkoutSession.id)).all()
    seen = set()
    for session, length, distance in rows:
        week = weeks.get(streak.monday_of(local_date(session, zone)))
        if week is None:
            continue
        if session.id not in seen:
            seen.add(session.id)
            week['sessions'] += 1
            week['durations'].append(0)
        if length is not None:
            week['durations'].append(length)
        if distance is not None:
            week['distances'].append(Decimal(distance))
    items = []
    for start, week in weeks.items():
        distance = total(week['distances'])
        items.append(dict(week_start=start, sessions=week['sessions'],
                          duration_s=sum(week['durations']) if week['sessions'] else None,
                          distance_km=None if distance is None else rounded(distance)))
    distance = total([item['distance_km'] for item in items])
    return dict(weeks=items, sessions=sum(item['sessions'] for item in items),
                duration_s=total([item['duration_s'] for item in items]),
                distance_km=None if distance is None else rounded(distance))
