"""Cardio sessions: derived figures, read shapes and the session logged by hand."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID

from sqlalchemy import select

from app import clock
from app.catalog.service import archived_ids, flags, scope
from app.errors import ApiError
from app.models import Exercise, WorkoutCardioEntry, WorkoutSession

CENT = Decimal('0.01')
DURATION = (60, 86400)
DISTANCE = (Decimal('0.01'), Decimal('1000'))
HEART_RATE = (30, 250)
NOTES_MAX = 500
WINDOW = timedelta(days=30)


def km(value):
    return None if value is None else float(Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP))


def pace(duration_s, distance):
    """Seconds per kilometer rounded half up, or None without distance."""
    if not distance:
        return None
    return int((Decimal(duration_s or 0) / Decimal(distance)).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def entry_figures(entries):
    """(duration_s, distance_km, pace_s_per_km) of entries given as (duration_s, distance) pairs."""
    duration = sum(d or 0 for d, _ in entries)
    with_distance = [(d or 0, k) for d, k in entries if k is not None]
    distance = sum((Decimal(k) for _, k in with_distance), Decimal(0)) if with_distance else None
    return duration, km(distance), pace(sum(d for d, _ in with_distance), distance)


def cardio_figures(db, session_ids):
    """{session_id: (duration_s, distance_km, pace_s_per_km)} for the cardio sessions among the ids."""
    if not session_ids:
        return {}
    grouped = {}
    for session_id, duration, distance in db.execute(
            select(WorkoutCardioEntry.session_id, WorkoutCardioEntry.duration_s, WorkoutCardioEntry.distance_km)
            .where(WorkoutCardioEntry.session_id.in_(session_ids))):
        grouped.setdefault(session_id, []).append((duration, distance))
    return {identity: entry_figures(rows) for identity, rows in grouped.items()}


def entries_detail(db, session):
    rows = db.scalars(select(WorkoutCardioEntry).where(
        WorkoutCardioEntry.session_id == session.id).order_by(WorkoutCardioEntry.position)).all()
    result = []
    for row in rows:
        catalog = db.get(Exercise, row.exercise_id)
        result.append(dict(exercise_id=row.exercise_id, slug=catalog.slug, name=catalog.name, **flags(catalog),
                           duration_s=row.duration_s, distance_km=km(row.distance_km), avg_hr=row.avg_hr,
                           notes=row.notes, pace_s_per_km=pace(row.duration_s, row.distance_km)))
    return result


def number(value):
    return isinstance(value, (int, Decimal)) and not isinstance(value, bool)


def check_entry(raw):
    """Return (clean values, [{field, code}]) for one entry of a session logged by hand."""
    fields = []
    duration = raw.get('duration_s')
    if duration is None:
        fields.append(dict(field='duration_s', code='required'))
    elif not number(duration) or duration != int(duration):
        fields.append(dict(field='duration_s', code='not_integer'))
    elif not DURATION[0] <= duration <= DURATION[1]:
        fields.append(dict(field='duration_s', code='range'))
    distance = raw.get('distance_km')
    if distance is not None:
        if not number(distance) or not DISTANCE[0] <= Decimal(distance) <= DISTANCE[1]:
            fields.append(dict(field='distance_km', code='range'))
        elif Decimal(str(distance)) != Decimal(str(distance)).quantize(CENT):
            fields.append(dict(field='distance_km', code='decimals'))
    heart = raw.get('avg_hr')
    if heart is not None:
        if not number(heart) or heart != int(heart):
            fields.append(dict(field='avg_hr', code='not_integer'))
        elif not HEART_RATE[0] <= heart <= HEART_RATE[1]:
            fields.append(dict(field='avg_hr', code='range'))
    notes = raw.get('notes')
    if notes is not None:
        if not isinstance(notes, str):
            raise ApiError(422, 'invalid_request')
        notes = notes.strip() or None
        if notes is not None and len(notes) > NOTES_MAX:
            fields.append(dict(field='notes', code='too_long'))
    return fields, dict(duration_s=duration, distance_km=None if distance is None else Decimal(str(distance)),
                        avg_hr=heart, notes=notes)


def parse_start(value):
    if not isinstance(value, str):
        raise ApiError(422, 'invalid_request')
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        raise ApiError(422, 'invalid_request')
    if parsed.tzinfo is None:
        raise ApiError(422, 'invalid_request')
    return parsed


def log_by_hand(db, member, body):
    """Create a finished cardio session at once; never reads or changes the member's draft."""
    from app.workouts.service import clean_name, default_name
    if not isinstance(body, dict) or not isinstance(body.get('entries', []), list):
        raise ApiError(422, 'invalid_request')
    if body.get('name') is not None and not isinstance(body['name'], str):
        raise ApiError(422, 'invalid_request')
    raw = body.get('entries') or []
    if any(not isinstance(item, dict) for item in raw):
        raise ApiError(422, 'invalid_request')
    start = parse_start(body['started_at']) if body.get('started_at') is not None else None
    if not raw:
        raise ApiError(422, 'no_entries')
    clean = []
    for index, item in enumerate(raw):
        fields, values = check_entry(item)
        if fields:
            raise ApiError(422, 'invalid_entry', entry_index=index, fields=fields)
        clean.append(values)
    ids = []
    for item in raw:
        try:
            ids.append(UUID(str(item.get('exercise_id'))))
        except ValueError:
            raise ApiError(422, 'unknown_exercise')
    found = {row.id: row for row in db.scalars(select(Exercise).where(Exercise.id.in_(ids), scope(member)))}
    if len(found) != len(set(ids)):
        raise ApiError(422, 'unknown_exercise')
    archived = archived_ids(db, member, ids)
    if archived:
        raise ApiError(422, 'exercise_archived', exercise_ids=[str(i) for i in archived])
    wrong = [i for i in dict.fromkeys(ids) if found[i].kind != 'cardio']
    if wrong:
        raise ApiError(422, 'wrong_kind', exercise_ids=[str(i) for i in wrong])
    given = body.get('name')
    name = clean_name(given) if given is not None and given.strip() else None
    now = clock.now()
    total = timedelta(seconds=sum(v['duration_s'] for v in clean))
    started = clock.aware(start).astimezone(timezone.utc) if start is not None else now - total
    if started < now - WINDOW or started + total > now:
        raise ApiError(422, 'invalid_started_at')
    session = WorkoutSession(member_id=member.id, routine_id=None, kind='cardio', started_at=started,
                             finished_at=started + total,
                             routine_name=name or default_name(member, started, 'Cardio'))
    db.add(session)
    db.flush()
    for position, (values, identity) in enumerate(zip(clean, ids)):
        db.add(WorkoutCardioEntry(session_id=session.id, position=position, exercise_id=identity, **values))
    db.commit()
    return session
