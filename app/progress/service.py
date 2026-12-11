from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import and_, func, select

from app import clock
from app.history.service import duration, rounded, visible
from app.workouts.cardio import cardio_figures
from app.models import WorkoutSession, WorkoutSessionExercise, WorkoutSessionSet


def local_zone(member):
    try:
        return ZoneInfo(member.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo('Europe/Madrid')


def local_window(member, days):
    zone = local_zone(member)
    today = clock.aware(clock.now()).astimezone(zone).date()
    first = today - timedelta(days=today.weekday()) if days == 7 else today
    start = datetime.combine(first, time.min, tzinfo=zone)
    end = datetime.combine(first + timedelta(days=days), time.min, tzinfo=zone)
    return first, start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def week_progress(db, member):
    week_start, start, end = local_window(member, 7)
    count, volume = db.execute(
        select(func.count(func.distinct(WorkoutSession.id)),
               func.sum(WorkoutSessionSet.weight_kg * WorkoutSessionSet.reps))
        .outerjoin(WorkoutSessionExercise,
                   WorkoutSessionExercise.session_id == WorkoutSession.id)
        .outerjoin(WorkoutSessionSet,
                   and_(WorkoutSessionSet.session_exercise_id == WorkoutSessionExercise.id,
                        WorkoutSessionSet.completed.is_(True)))
        .where(WorkoutSession.member_id == member.id,
               WorkoutSession.started_at >= start,
               WorkoutSession.started_at < end,
               *visible())).one()
    return dict(week_start=week_start, week_end=week_start + timedelta(days=6),
                sessions=count or 0, volume_kg=rounded(volume))


def todays_sessions(db, member):
    _, start, end = local_window(member, 1)
    rows = db.scalars(select(WorkoutSession).where(
        WorkoutSession.member_id == member.id,
        WorkoutSession.started_at >= start,
        WorkoutSession.started_at < end,
        *visible()).order_by(WorkoutSession.started_at.asc(), WorkoutSession.id.asc())).all()
    cardio = cardio_figures(db, [row.id for row in rows if row.kind == 'cardio'])
    result = []
    for row in rows:
        length, distance, _ = cardio.get(row.id, (0, None, None)) if row.kind == 'cardio' else (duration(row), None, None)
        result.append(dict(id=row.id, started_at=clock.aware(row.started_at), routine_name=row.routine_name,
                           kind=row.kind, duration_s=length, distance_km=distance))
    return result


def training_progress(db, member):
    from app.progress import streak, target
    week = week_progress(db, member)
    days = streak.local_days(db, member)
    current, best = streak.streak(db, member, days)
    summary = target.read(db, member)
    return dict(week, active_days=streak.active_days(days, week['week_start']),
                target=summary, streak={'current_weeks': current, 'best_weeks': best})
