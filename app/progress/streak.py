from collections import Counter
from datetime import timedelta

from sqlalchemy import select

from app import clock
from app.history.service import visible
from app.models import WorkoutSession
from app.progress import target
from app.progress.service import local_zone


def local_days(db, member):
    zone = local_zone(member)
    rows = db.scalars(select(WorkoutSession.started_at).where(
        WorkoutSession.member_id == member.id, *visible())).all()
    return [clock.aware(started).astimezone(zone).date() for started in rows]


def monday_of(day):
    return day - timedelta(days=day.weekday())


def streak(db, member, days=None):
    """(current_weeks, best_weeks) from complete Monday-Sunday weeks, recomputed at every read."""
    days = local_days(db, member) if days is None else days
    if not days:
        return 0, 0
    stored = target.targets(db, member)
    weekly = Counter(monday_of(day) for day in days)
    last = target.current_monday(member) - timedelta(days=7)
    week, run, best = monday_of(min(days)), 0, 0
    while week <= last:
        run = run + 1 if weekly[week] >= target.target_for(stored, week) else 0
        best = max(best, run)
        week += timedelta(days=7)
    return run, best


def active_days(days, week_start):
    end = week_start + timedelta(days=7)
    return len({day for day in days if week_start <= day < end})
