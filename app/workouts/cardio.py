"""Cardio sessions: derived figures, read shapes and the session logged by hand."""
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID

from sqlalchemy import select, delete

from app import clock
from app.catalog.service import archived_ids, flags, scope
from app.errors import ApiError
from app.models import Exercise, WorkoutCardioEntry, WorkoutSession

CENT = Decimal('0.01')
DURATION = (60, 86400)
DRAFT_DURATION = (0, 86400)
MAX_ENTRIES = 40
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
    if isinstance(value, bool):
        return False
    return isinstance(value, int) or (isinstance(value, Decimal) and value.is_finite())


def check_entry(raw, draft=False):
    """Return ([{field, code}], clean values) for one entry; a draft accepts a missing duration and 0 s."""
    fields = []
    duration = raw.get('duration_s')
    low = (DRAFT_DURATION if draft else DURATION)[0]
    if duration is None:
        if not draft:
            fields.append(dict(field='duration_s', code='required'))
    elif not number(duration) or duration != int(duration):
        fields.append(dict(field='duration_s', code='not_integer'))
    elif not low <= duration <= DURATION[1]:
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


def decimals(value):
    """A JSON float read by pydantic becomes a Decimal through its text, so two decimals stay exact."""
    return Decimal(str(value)) if isinstance(value, float) and value == value and abs(value) != float('inf') else value


def cardio_response(db, session):
    from app.history.service import session_payload
    payload = session_payload(db, session)
    return dict(session=payload, summary=dict(kind='cardio', duration_s=payload['duration_s'],
                distance_km=payload['distance_km'], entries=len(payload['entries']),
                pace_s_per_km=payload['pace_s_per_km']))


def ordered_entries(db, draft):
    return list(db.scalars(select(WorkoutCardioEntry).where(
        WorkoutCardioEntry.session_id == draft.id).order_by(WorkoutCardioEntry.position)))


def draft_entries(db, draft):
    result = []
    for row in ordered_entries(db, draft):
        catalog = db.get(Exercise, row.exercise_id)
        result.append(dict(exercise_id=row.exercise_id, slug=catalog.slug, name=catalog.name, **flags(catalog),
                           duration_s=row.duration_s, distance_km=km(row.distance_km), avg_hr=row.avg_hr,
                           notes=row.notes, target_duration_s=row.target_duration_s,
                           target_distance_km=km(row.target_distance_km),
                           running_since=None if row.running_since is None else clock.aware(row.running_since)))
    return result


def stopped(row, now):
    """Duration of an entry when it stops at `now`: stored seconds plus whole seconds since it started running."""
    if row.running_since is None:
        return row.duration_s
    spent = max(0, int((clock.aware(now) - clock.aware(row.running_since)).total_seconds()))
    return min(DURATION[1], (row.duration_s or 0) + spent)


def exercise_ids(raw):
    ids = []
    for item in raw:
        try:
            ids.append(UUID(str(item.get('exercise_id'))))
        except ValueError:
            raise ApiError(422, 'unknown_exercise')
    return ids


def save_draft(db, member, draft, data):
    from app.workouts.service import clean_name, bump, detail
    if data.exercises is not None:
        raise ApiError(422, 'draft_kind_mismatch')
    if data.entries is None:
        raise ApiError(422, 'invalid_request')
    name = None
    if data.name is not None:
        if draft.routine_id is not None:
            raise ApiError(422, 'name_not_editable')
        name = clean_name(data.name)
    clean = []
    for index, item in enumerate(data.entries):
        item = {key: decimals(value) for key, value in item.items()}
        if item.get('notes') is not None and not isinstance(item['notes'], str):
            raise ApiError(422, 'invalid_request')
        fields, values = check_entry(item, draft=True)
        if fields:
            raise ApiError(422, 'invalid_entry', entry_index=index, fields=fields)
        clean.append(values)
    ids = exercise_ids(data.entries)
    found = {row.id: row for row in db.scalars(select(Exercise).where(Exercise.id.in_(ids), scope(member)))}
    if len(found) != len(set(ids)):
        raise ApiError(422, 'unknown_exercise')
    existing = ordered_entries(db, draft)
    held = {row.exercise_id for row in existing}
    archived = archived_ids(db, member, [i for i in ids if i not in held])
    if archived:
        raise ApiError(422, 'exercise_archived', exercise_ids=[str(i) for i in archived])
    wrong = [i for i in dict.fromkeys(ids) if found[i].kind != 'cardio']
    if wrong:
        raise ApiError(422, 'wrong_kind', exercise_ids=[str(i) for i in wrong])
    if any(row.running_since is not None for row in existing) and (
            len(ids) != len(existing) or any(a != row.exercise_id for a, row in zip(ids, existing))):
        raise ApiError(422, 'timer_running')
    bump(db, member, draft, data.base_version, **({'routine_name': name} if name is not None else {}))
    targets = defaultdict(deque)
    for row in existing:
        targets[row.exercise_id].append(row)
    timers = {position: (row.duration_s, row.running_since) for position, row in enumerate(existing)
              if row.running_since is not None}
    previous = {position: row for position, row in enumerate(existing)}
    db.execute(delete(WorkoutCardioEntry).where(WorkoutCardioEntry.session_id == draft.id))
    for position, (values, identity) in enumerate(zip(clean, ids)):
        before = targets[identity].popleft() if targets[identity] else None
        if position in timers:
            values = dict(values, duration_s=timers[position][0])
        db.add(WorkoutCardioEntry(
            session_id=draft.id, position=position, exercise_id=identity,
            target_duration_s=before.target_duration_s if before else None,
            target_distance_km=before.target_distance_km if before else None,
            running_since=timers[position][1] if position in timers else None, **values))
    db.commit()
    db.refresh(draft)
    return detail(db, draft)


def timer(db, member, data):
    from app.workouts.service import current_draft, conflict, bump, detail
    draft = current_draft(db, member)
    if draft is None:
        raise ApiError(404, 'not_found')
    if draft.kind != 'cardio':
        raise ApiError(422, 'draft_kind_mismatch')
    if draft.version != data.base_version:
        conflict(db, draft, 'version_conflict')
    rows = ordered_entries(db, draft)
    if not 0 <= data.entry_index < len(rows):
        raise ApiError(422, 'invalid_entry_index')
    row = rows[data.entry_index]
    running = row.running_since is not None
    applies = {'start': not running and row.duration_s is None,
               'resume': not running and row.duration_s is not None,
               'pause': running}[data.action]
    if not applies:
        conflict(db, draft, 'invalid_timer_action')
    now = clock.now()
    bump(db, member, draft, data.base_version)
    if data.action == 'pause':
        row.duration_s, row.running_since = stopped(row, now), None
    else:
        for other in rows:
            if other is not row and other.running_since is not None:
                other.duration_s, other.running_since = stopped(other, now), None
        row.running_since = now
    db.commit()
    db.refresh(draft)
    return detail(db, draft)


def finish_draft(db, member, draft, data):
    from app.workouts.service import conflict, bump
    if draft.version != data.base_version:
        conflict(db, draft, 'version_conflict')
    rows = ordered_entries(db, draft)
    if not rows:
        raise ApiError(422, 'no_entries')
    now = clock.now()
    durations = [stopped(row, now) for row in rows]
    for index, (row, duration) in enumerate(zip(rows, durations)):
        fields, _ = check_entry(dict(duration_s=duration, distance_km=row.distance_km,
                                     avg_hr=row.avg_hr, notes=row.notes))
        if fields:
            raise ApiError(422, 'invalid_entry', entry_index=index, fields=fields)
    bump(db, member, draft, data.base_version, finished_at=now, draft_of=None)
    for row, duration in zip(rows, durations):
        row.duration_s, row.running_since = duration, None
    db.commit()
    db.refresh(draft)
    return cardio_response(db, draft)
