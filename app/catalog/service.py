"""Catalog and custom exercise rules: visibility, names, creation, editing, picker and library."""
from decimal import Decimal
from uuid import UUID
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from app import clock
from app.errors import ApiError
from app.models import (Exercise, Routine, RoutineExercise, WorkoutCardioEntry, WorkoutSession, WorkoutSessionExercise,
                        WorkoutSessionSet)
from app.name_key import name_key

MUSCLE_GROUPS = {'back', 'biceps', 'calves', 'chest', 'core', 'glutes', 'hamstrings', 'quads',
                 'shoulders', 'traps', 'triceps', 'other'}
EQUIPMENT = {'barbell', 'bodyweight', 'cable', 'dumbbell', 'machine', 'other'}
KIND = 'strength'
KINDS = ('strength', 'cardio')
MAX_NAME = 80


def scope(member):
    """SQL clause: the catalog plus the member's own exercises."""
    return or_(Exercise.member_id.is_(None), Exercise.member_id == member.id)


def parse_id(value):
    try:
        return UUID(str(value))
    except ValueError:
        raise ApiError(404, 'not_found')


def get_visible(db, member, exercise_id):
    row = db.scalar(select(Exercise).where(Exercise.id == parse_id(exercise_id), scope(member)))
    if row is None:
        raise ApiError(404, 'not_found')
    return row


def last_performed(db, member, ids=None):
    query = (select(WorkoutSessionExercise.exercise_id, func.max(WorkoutSession.finished_at))
             .join(WorkoutSession, WorkoutSession.id == WorkoutSessionExercise.session_id)
             .join(WorkoutSessionSet, WorkoutSessionSet.session_exercise_id == WorkoutSessionExercise.id)
             .where(WorkoutSession.member_id == member.id, WorkoutSession.finished_at.is_not(None),
                    WorkoutSession.deleted_at.is_(None), WorkoutSessionSet.completed.is_(True))
             .group_by(WorkoutSessionExercise.exercise_id))
    cardio = (select(WorkoutCardioEntry.exercise_id, func.max(WorkoutSession.finished_at))
              .join(WorkoutSession, WorkoutSession.id == WorkoutCardioEntry.session_id)
              .where(WorkoutSession.member_id == member.id, WorkoutSession.finished_at.is_not(None),
                     WorkoutSession.deleted_at.is_(None))
              .group_by(WorkoutCardioEntry.exercise_id))
    if ids is not None:
        query = query.where(WorkoutSessionExercise.exercise_id.in_(ids))
        cardio = cardio.where(WorkoutCardioEntry.exercise_id.in_(ids))
    result = {}
    for key, value in list(db.execute(query)) + list(db.execute(cardio)):
        value = clock.aware(value)
        if key not in result or value > result[key]:
            result[key] = value
    return result


def flags(exercise):
    return dict(custom=exercise.member_id is not None, archived=exercise.archived_at is not None)


def serialize(exercise, performed=None):
    custom = exercise.member_id is not None
    return dict(id=exercise.id, slug=exercise.slug, name=exercise.name, kind=exercise.kind,
                custom=custom, archived=exercise.archived_at is not None,
                muscle_group=exercise.muscle_group if custom else None,
                equipment=exercise.equipment if custom else None, last_performed_at=performed)


def order(rows):
    return sorted(rows, key=lambda row: (row.name.casefold(), str(row.id)))


def picker(db, member, q='', kind=KIND):
    if kind not in KINDS:
        raise ApiError(422, 'invalid_request')
    query = q.strip().casefold()
    rows = db.scalars(select(Exercise).where(scope(member), Exercise.archived_at.is_(None), Exercise.kind == kind))
    return [dict(id=row.id, slug=row.slug, name=row.name, kind=row.kind, custom=row.member_id is not None)
            for row in order(rows) if query in row.name.casefold()]


def library(db, member, q='', source='all', archived=None, kind='all'):
    if source not in ('all', 'mine') or archived not in (None, 'true', 'false') or kind not in ('all', *KINDS):
        raise ApiError(422, 'invalid_request')
    if archived == 'true':
        clause = and_(Exercise.member_id == member.id, Exercise.archived_at.is_not(None))
    else:
        clause = and_(Exercise.member_id == member.id if source == 'mine' else scope(member),
                      Exercise.archived_at.is_(None))
    if kind != 'all':
        clause = and_(clause, Exercise.kind == kind)
    query = q.strip().casefold()
    rows = [row for row in order(db.scalars(select(Exercise).where(clause))) if query in row.name.casefold()]
    performed = last_performed(db, member, [row.id for row in rows]) if rows else {}
    return dict(items=[serialize(row, performed.get(row.id)) for row in rows])


def used_by(db, member, exercise_id, row):
    """True when a stored row references the exercise; for a catalog exercise only the member's own rows count."""
    if row.member_id is not None:
        return is_referenced(db, exercise_id)
    return (db.scalar(select(RoutineExercise.id).join(Routine, Routine.id == RoutineExercise.routine_id).where(
                RoutineExercise.exercise_id == exercise_id, Routine.member_id == member.id).limit(1)) is not None
            or db.scalar(select(WorkoutSessionExercise.id).join(
                WorkoutSession, WorkoutSession.id == WorkoutSessionExercise.session_id).where(
                WorkoutSessionExercise.exercise_id == exercise_id,
                WorkoutSession.member_id == member.id).limit(1)) is not None
            or db.scalar(select(WorkoutCardioEntry.id).join(
                WorkoutSession, WorkoutSession.id == WorkoutCardioEntry.session_id).where(
                WorkoutCardioEntry.exercise_id == exercise_id,
                WorkoutSession.member_id == member.id).limit(1)) is not None)


def cardio_summary(db, member, exercise_id):
    """{sessions, duration_s, distance_km, last} over finished, non-deleted cardio sessions; missing figures are null."""
    rows = db.execute(
        select(WorkoutSession, WorkoutCardioEntry)
        .join(WorkoutCardioEntry, WorkoutCardioEntry.session_id == WorkoutSession.id)
        .where(WorkoutSession.member_id == member.id, WorkoutSession.finished_at.is_not(None),
               WorkoutSession.deleted_at.is_(None), WorkoutCardioEntry.exercise_id == exercise_id)).all()
    if not rows:
        return dict(sessions=0, duration_s=None, distance_km=None, last=None)
    durations = [entry.duration_s for _, entry in rows if entry.duration_s is not None]
    distances = [Decimal(entry.distance_km) for _, entry in rows if entry.distance_km is not None]
    session, entry = max(rows, key=lambda row: (clock.aware(row[0].finished_at), str(row[0].id), row[1].position))
    return dict(sessions=len({s.id for s, _ in rows}),
                duration_s=sum(durations) if durations else None,
                distance_km=float(sum(distances)) if distances else None,
                last=dict(performed_at=clock.aware(session.finished_at), duration_s=entry.duration_s,
                          distance_km=None if entry.distance_km is None else float(entry.distance_km)))


def history_summary(db, member, exercise_id):
    """{sessions, sets, last, best} over the member's finished, non-deleted sessions; a missing figure is null."""
    from app.progress.records import heavier, local_date
    from app.progress.service import local_zone
    rows = db.execute(
        select(WorkoutSession, WorkoutSessionExercise.id, WorkoutSessionSet.weight_kg, WorkoutSessionSet.reps)
        .join(WorkoutSessionExercise, WorkoutSessionExercise.session_id == WorkoutSession.id)
        .join(WorkoutSessionSet, WorkoutSessionSet.session_exercise_id == WorkoutSessionExercise.id)
        .where(WorkoutSession.member_id == member.id, WorkoutSession.finished_at.is_not(None),
               WorkoutSession.deleted_at.is_(None), WorkoutSessionExercise.exercise_id == exercise_id,
               WorkoutSessionSet.completed.is_(True))
        .order_by(WorkoutSession.started_at, WorkoutSession.id, WorkoutSessionExercise.position,
                  WorkoutSessionSet.position)).all()
    if not rows:
        return dict(sessions=0, sets=0, last=None, best=None)
    zone = local_zone(member)
    best = None
    for session, _, weight, reps in rows:
        weight, reps = Decimal(weight or 0), reps or 0
        if weight > 0 and heavier(weight, reps, best):
            best = (weight, reps, session)
    newest = max({row[0].id: row[0] for row in rows}.values(),
                 key=lambda s: (clock.aware(s.finished_at), str(s.id)))
    first = next(row[1] for row in rows if row[0].id == newest.id)
    sets = [dict(weight_kg=float(w or 0), reps=r or 0) for s, e, w, r in rows if e == first]
    weight, reps, session = best if best else (None, None, None)
    return dict(sessions=len({row[0].id for row in rows}), sets=len(rows),
                last=dict(performed_at=clock.aware(newest.finished_at), sets=sets),
                best=None if best is None else dict(weight_kg=float(weight), reps=reps,
                                                    date=local_date(session, zone), session_id=session.id))


def read(db, member, exercise_id):
    row = get_visible(db, member, exercise_id)
    routines = db.scalar(select(func.count(func.distinct(RoutineExercise.routine_id))).join(
        Routine, Routine.id == RoutineExercise.routine_id).where(
        RoutineExercise.exercise_id == row.id, Routine.member_id == member.id, Routine.deleted_at.is_(None)))
    return dict(serialize(row, last_performed(db, member, [row.id]).get(row.id)),
                used=used_by(db, member, row.id, row), routines=routines or 0,
                summary=(cardio_summary if row.kind == 'cardio' else history_summary)(db, member, row.id))


def validate(data, stored_kind=None):
    """stored_kind is None on create (an absent kind means strength) and the stored kind on edit."""
    fields = []
    name = data.get('name')
    stored = None
    if not isinstance(name, str):
        fields.append(dict(field='name', code='required'))
    else:
        stored = ' '.join(name.split())
        if not stored:
            fields.append(dict(field='name', code='required'))
        elif len(stored) > MAX_NAME:
            fields.append(dict(field='name', code='too_long'))
    kind = data.get('kind')
    if stored_kind is None:
        kind_ok = kind is None or (isinstance(kind, str) and kind in KINDS)
        effective = kind if kind_ok and kind is not None else KIND
    else:
        kind_ok = kind is None or kind == stored_kind
        effective = stored_kind
    for field, allowed in (('muscle_group', MUSCLE_GROUPS), ('equipment', EQUIPMENT)):
        value = data.get(field)
        if value is None:
            continue
        if effective == 'cardio':
            fields.append(dict(field=field, code='not_applicable'))
        elif not isinstance(value, str) or value not in allowed:
            fields.append(dict(field=field, code='invalid_value'))
    if not kind_ok:
        fields.append(dict(field='kind', code='invalid_value'))
    if fields:
        raise ApiError(422, 'invalid_exercise', fields=fields)
    return stored, effective


def find_duplicate(db, member, key, exclude=None):
    query = select(Exercise).where(Exercise.name_key == key, scope(member))
    if exclude is not None:
        query = query.where(Exercise.id != exclude)
    return db.scalars(query.order_by(Exercise.member_id.is_(None).desc(), Exercise.id)).first()


def duplicate(existing):
    return ApiError(409, 'duplicate_name', existing=dict(
        id=str(existing.id), name=existing.name, custom=existing.member_id is not None,
        archived=existing.archived_at is not None))


def create(db, member, data):
    stored, kind = validate(data)
    key = name_key(stored)
    existing = find_duplicate(db, member, key)
    if existing is not None:
        raise duplicate(existing)
    now = clock.now()
    row = Exercise(member_id=member.id, name=stored, name_key=key, kind=kind,
                   muscle_group=data.get('muscle_group'), equipment=data.get('equipment'),
                   created_at=now, updated_at=now)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        winner = find_duplicate(db, member, key)
        if winner is None:
            raise
        raise duplicate(winner)
    return serialize(row)


def own_or_guard(db, member, exercise_id):
    """The member's own exercise; 404 for an unknown or foreign one, 409 for a catalog one."""
    row = get_visible(db, member, exercise_id)
    if row.member_id is None:
        raise ApiError(409, 'catalog_exercise')
    return row


def update(db, member, exercise_id, data):
    row = own_or_guard(db, member, exercise_id)
    if row.archived_at is not None:
        raise ApiError(409, 'exercise_archived')
    stored, _ = validate(data, row.kind)
    key = name_key(stored)
    existing = find_duplicate(db, member, key, exclude=row.id) if key != row.name_key else None
    if existing is not None:
        raise duplicate(existing)
    row.name, row.name_key = stored, key
    row.muscle_group, row.equipment = data.get('muscle_group'), data.get('equipment')
    row.updated_at = clock.now()
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        winner = find_duplicate(db, member, key, exclude=row.id)
        if winner is None:
            raise
        raise duplicate(winner)
    return serialize(row, last_performed(db, member, [row.id]).get(row.id))


def is_referenced(db, exercise_id):
    """True when any routine item or session exercise row (deleted routines, sessions and drafts included) points to it."""
    return (db.scalar(select(RoutineExercise.id).where(RoutineExercise.exercise_id == exercise_id).limit(1)) is not None
            or db.scalar(select(WorkoutSessionExercise.id).where(
                WorkoutSessionExercise.exercise_id == exercise_id).limit(1)) is not None
            or db.scalar(select(WorkoutCardioEntry.id).where(
                WorkoutCardioEntry.exercise_id == exercise_id).limit(1)) is not None)


def archive(db, member, row):
    if row.archived_at is None:
        row.archived_at = row.updated_at = clock.now()
        db.commit()
    return dict(outcome='archived', exercise=serialize(row, last_performed(db, member, [row.id]).get(row.id)))


def delete(db, member, exercise_id):
    """Delete for good when nothing references the exercise, archive it otherwise."""
    row = own_or_guard(db, member, exercise_id)
    if row.archived_at is not None or is_referenced(db, row.id):
        return archive(db, member, row)
    identity = row.id
    try:
        db.delete(row)
        db.commit()
    except IntegrityError:
        db.rollback()
        return archive(db, member, own_or_guard(db, member, identity))
    return dict(outcome='deleted', exercise=None)


def restore(db, member, exercise_id):
    row = own_or_guard(db, member, exercise_id)
    if row.archived_at is not None:
        row.archived_at, row.updated_at = None, clock.now()
        db.commit()
    return serialize(row, last_performed(db, member, [row.id]).get(row.id))


def archived_ids(db, member, ids):
    """Ids, in the given order and without repeats, of archived exercises among them."""
    found = set(db.scalars(select(Exercise.id).where(
        Exercise.id.in_(ids), scope(member), Exercise.archived_at.is_not(None))))
    return [identity for identity in dict.fromkeys(ids) if identity in found]
