from base64 import b64decode, urlsafe_b64encode
from binascii import Error as DecodeError
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID

from sqlalchemy import func, or_, select, update

from app import clock
from app.errors import ApiError
from app.catalog.service import flags
from app.models import Exercise, WorkoutSession, WorkoutSessionExercise, WorkoutSessionSet
from app.workouts.cardio import cardio_figures, entries_detail
from app.workouts.service import ordered_exercises, ordered_sets

PAGE_SIZE = 20


def visible():
    return (WorkoutSession.finished_at.is_not(None), WorkoutSession.deleted_at.is_(None))


def duration(session):
    return max(0, int((clock.aware(session.finished_at) - clock.aware(session.started_at)).total_seconds()))


def rounded(value):
    return float(Decimal(str(value or 0)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def encode_cursor(session):
    stamp = clock.aware(session.started_at).astimezone(timezone.utc).isoformat()
    return urlsafe_b64encode(f'{stamp}|{session.id}'.encode()).decode().rstrip('=')


def decode_cursor(value):
    try:
        raw = b64decode((value + '=' * (-len(value) % 4)).encode(), altchars=b'-_', validate=True)
        stamp, identity = raw.decode().split('|')
        when = clock.aware(datetime.fromisoformat(stamp)).astimezone(timezone.utc)
        return when, UUID(identity)
    except (ValueError, UnicodeDecodeError, DecodeError):
        raise ApiError(422, 'invalid_request')


def figures(db, ids):
    if not ids:
        return {}
    rows = db.execute(select(WorkoutSession.id, func.count(WorkoutSessionSet.id),
                             func.sum(WorkoutSessionSet.weight_kg * WorkoutSessionSet.reps))
                      .join(WorkoutSessionExercise, WorkoutSessionExercise.session_id == WorkoutSession.id)
                      .join(WorkoutSessionSet,
                            WorkoutSessionSet.session_exercise_id == WorkoutSessionExercise.id)
                      .where(WorkoutSession.id.in_(ids))
                      .group_by(WorkoutSession.id)).all()
    return {identity: (count, rounded(volume)) for identity, count, volume in rows}


def item(row, totals, cardio):
    base = dict(id=row.id, started_at=clock.aware(row.started_at), routine_name=row.routine_name,
                free=row.routine_id is None, kind=row.kind)
    if row.kind == 'cardio':
        length, distance, rhythm = cardio.get(row.id, (0, None, None))
        return dict(base, duration_s=length, sets=None, volume_kg=None, distance_km=distance, pace_s_per_km=rhythm)
    return dict(base, duration_s=duration(row), sets=totals.get(row.id, (0, 0.0))[0],
                volume_kg=totals.get(row.id, (0, 0.0))[1], distance_km=None, pace_s_per_km=None)


def list_sessions(db, member, cursor):
    query = select(WorkoutSession).where(WorkoutSession.member_id == member.id, *visible())
    if cursor is not None:
        when, identity = decode_cursor(cursor)
        query = query.where(or_(
            WorkoutSession.started_at < when,
            (WorkoutSession.started_at == when) & (WorkoutSession.id < identity),
        ))
    rows = list(db.scalars(query.order_by(
        WorkoutSession.started_at.desc(), WorkoutSession.id.desc()).limit(PAGE_SIZE + 1)))
    page = rows[:PAGE_SIZE]
    next_cursor = encode_cursor(page[-1]) if len(rows) > PAGE_SIZE else None
    totals = figures(db, [row.id for row in page if row.kind != 'cardio'])
    cardio = cardio_figures(db, [row.id for row in page if row.kind == 'cardio'])
    items = [item(row, totals, cardio) for row in page]
    return dict(items=items, next_cursor=next_cursor)


def owned(db, member, session_id):
    session = db.scalar(select(WorkoutSession).where(
        WorkoutSession.id == session_id, WorkoutSession.member_id == member.id, *visible()))
    if session is None:
        raise ApiError(404, 'not_found')
    return session


def session_detail(db, member, session_id):
    return dict(session=session_payload(db, owned(db, member, session_id)))


def session_payload(db, session):
    base = dict(id=session.id, kind=session.kind, routine_id=session.routine_id,
                routine_name=session.routine_name, free=session.routine_id is None,
                started_at=clock.aware(session.started_at), finished_at=clock.aware(session.finished_at))
    if session.kind == 'cardio':
        length, distance, rhythm = cardio_figures(db, [session.id]).get(session.id, (0, None, None))
        return dict(base, duration_s=length, sets=None, volume_kg=None, distance_km=distance,
                    pace_s_per_km=rhythm, exercises=[], entries=entries_detail(db, session))
    exercises = []
    count = 0
    volume = Decimal('0')
    for row in ordered_exercises(db, session):
        catalog = db.get(Exercise, row.exercise_id)
        stored = ordered_sets(db, row)
        load = sum((item.weight_kg or 0) * (item.reps or 0) for item in stored)
        count += len(stored)
        volume += load
        exercises.append(dict(exercise_id=row.exercise_id, slug=catalog.slug, name=catalog.name, **flags(catalog),
                              notes=row.notes, volume_kg=rounded(load),
                              sets=[dict(weight_kg=float(item.weight_kg), reps=item.reps)
                                    for item in stored]))
    return dict(base, duration_s=duration(session), sets=count, volume_kg=rounded(volume),
                distance_km=None, pace_s_per_km=None, exercises=exercises, entries=[])


def delete_session(db, member, session_id):
    result = db.execute(update(WorkoutSession).where(
        WorkoutSession.id == session_id, WorkoutSession.member_id == member.id,
        WorkoutSession.finished_at.is_not(None), WorkoutSession.deleted_at.is_(None)
    ).values(deleted_at=clock.now()).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        db.rollback()
        raise ApiError(404, 'not_found')
    db.commit()
