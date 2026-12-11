from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select

from app import clock
from app.errors import ApiError
from app.history.service import rounded, visible
from app.catalog.service import scope
from app.models import Exercise, WorkoutSession, WorkoutSessionExercise, WorkoutSessionSet
from app.progress import streak
from app.progress.service import local_zone

WEEKS = 12


def set_rows(db, member, exclude=None):
    """Completed sets of finished, non-deleted sessions as (session, exercise_id, weight, reps)."""
    query = (select(WorkoutSession, WorkoutSessionExercise.exercise_id,
                    WorkoutSessionSet.weight_kg, WorkoutSessionSet.reps)
             .join(WorkoutSessionExercise, WorkoutSessionExercise.session_id == WorkoutSession.id)
             .join(WorkoutSessionSet, WorkoutSessionSet.session_exercise_id == WorkoutSessionExercise.id)
             .where(WorkoutSession.member_id == member.id, *visible(),
                    WorkoutSessionSet.completed.is_(True))
             .order_by(WorkoutSession.started_at, WorkoutSession.id,
                       WorkoutSessionExercise.position, WorkoutSessionSet.position))
    if exclude is not None:
        query = query.where(WorkoutSession.id != exclude)
    return [(s, e, Decimal(w or 0), r or 0) for s, e, w, r in db.execute(query).all()]


def local_date(session, zone):
    return clock.aware(session.started_at).astimezone(zone).date()


def heavier(weight, reps, best):
    """True when (weight, reps) beats best: a heavier load, or the same load with more reps."""
    return best is None or (weight, reps) > (best[0], best[1])


def top_sets(rows):
    """{exercise_id: (weight, reps, session)} of the heaviest weighted set; rows come in date order,
    so a full tie keeps the earlier one."""
    best = {}
    for session, exercise_id, weight, reps in rows:
        if weight > 0 and heavier(weight, reps, best.get(exercise_id)):
            best[exercise_id] = (weight, reps, session)
    return best


def names(db, ids):
    if not ids:
        return {}
    return dict(db.execute(select(Exercise.id, Exercise.name).where(Exercise.id.in_(ids))).all())


def volumes(rows):
    totals = {}
    for session, _, weight, reps in rows:
        entry = totals.setdefault(session.id, [session, Decimal(0)])
        entry[1] += weight * reps
    return totals


def records(db, member):
    zone = local_zone(member)
    rows = set_rows(db, member)
    best = top_sets(rows)
    label = names(db, list(best))
    exercises = sorted((dict(exercise_id=key, name=label[key], weight_kg=float(weight), reps=reps,
                             date=local_date(session, zone))
                        for key, (weight, reps, session) in best.items()), key=lambda item: item['name'])
    best_session = None
    top = None
    for session, total in volumes(rows).values():
        if top is None or total > top[1] or (total == top[1] and session.started_at < top[0].started_at):
            top = (session, total)
    # a finished session always has a completed set, so it appears in the rows
    if top is not None:
        session, total = top
        best_session = dict(session_id=session.id, routine_name=session.routine_name,
                            volume_kg=rounded(total), date=local_date(session, zone))
    return dict(exercises=exercises, best_session=best_session,
                longest_streak_weeks=streak.streak(db, member)[1])


def window_start(member):
    zone = local_zone(member)
    today = clock.aware(clock.now()).astimezone(zone).date()
    return streak.monday_of(today) - timedelta(weeks=WEEKS - 1), zone


def in_window(rows, member):
    first, zone = window_start(member)
    return [row for row in rows if local_date(row[0], zone) >= first], zone


def exercise_list(db, member):
    rows, _ = in_window(set_rows(db, member), member)
    label = names(db, list({row[1] for row in rows}))
    return sorted((dict(exercise_id=key, name=name) for key, name in label.items()),
                  key=lambda item: item['name'])


def exercise_progression(db, member, exercise_id):
    try:
        identity = UUID(str(exercise_id))
    except ValueError:
        raise ApiError(404, 'not_found')
    exercise = db.scalar(select(Exercise).where(Exercise.id == identity, scope(member)))
    if exercise is None or exercise.kind == 'cardio':
        raise ApiError(404, 'not_found')
    rows, zone = in_window([row for row in set_rows(db, member) if row[1] == identity], member)
    per_session = {}
    for session, _, weight, reps in rows:
        entry = per_session.setdefault(session.id, dict(
            session=session, top=None, volume=Decimal(0)))
        if heavier(weight, reps, entry['top']):
            entry['top'] = (weight, reps)
        entry['volume'] += weight * reps
    points = [dict(session_id=item['session'].id, date=local_date(item['session'], zone),
                   top_weight_kg=float(item['top'][0]), top_reps=item['top'][1],
                   volume_kg=rounded(item['volume'])) for item in per_session.values()]
    return dict(exercise_id=exercise.id, name=exercise.name, points=points)


def weekly_volume(db, member):
    first, zone = window_start(member)
    weeks = {first + timedelta(weeks=index): dict(week_start=first + timedelta(weeks=index),
                                                  sessions=0, volume_kg=Decimal(0))
             for index in range(WEEKS)}
    sessions = db.scalars(select(WorkoutSession).where(
        WorkoutSession.member_id == member.id, WorkoutSession.kind == 'strength', *visible())).all()
    for session in sessions:
        week = weeks.get(streak.monday_of(local_date(session, zone)))
        if week is not None:
            week['sessions'] += 1
    for session, total in volumes(set_rows(db, member)).values():
        week = weeks.get(streak.monday_of(local_date(session, zone)))
        if week is not None:
            week['volume_kg'] += total
    return dict(weeks=[dict(item, volume_kg=rounded(item['volume_kg'])) for item in weeks.values()])


def new_records(db, member, session_id):
    """Exercises whose heaviest weighted set in the finished session beats the earlier sessions."""
    rows = set_rows(db, member)
    mine = top_sets([row for row in rows if row[0].id == session_id])
    earlier = top_sets([row for row in rows if row[0].id != session_id])
    label = names(db, list(mine))
    beaten = [dict(exercise_id=key, name=label[key], weight_kg=float(weight), reps=reps)
              for key, (weight, reps, _) in mine.items()
              if key in earlier and heavier(weight, reps, earlier[key])]
    return sorted(beaten, key=lambda item: item['name'])
