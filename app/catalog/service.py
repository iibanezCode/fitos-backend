"""Catalog and custom exercise rules: visibility, names, creation, editing, picker and library."""
from uuid import UUID
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from app import clock
from app.errors import ApiError
from app.models import Exercise, RoutineExercise, WorkoutSession, WorkoutSessionExercise, WorkoutSessionSet
from app.name_key import name_key

MUSCLE_GROUPS = {'back', 'biceps', 'calves', 'chest', 'core', 'glutes', 'hamstrings', 'quads',
                 'shoulders', 'traps', 'triceps', 'other'}
EQUIPMENT = {'barbell', 'bodyweight', 'cable', 'dumbbell', 'machine', 'other'}
KIND = 'strength'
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
    if ids is not None:
        query = query.where(WorkoutSessionExercise.exercise_id.in_(ids))
    return {key: clock.aware(value) for key, value in db.execute(query)}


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


def picker(db, member, q=''):
    query = q.strip().casefold()
    rows = db.scalars(select(Exercise).where(scope(member), Exercise.archived_at.is_(None)))
    return [dict(id=row.id, slug=row.slug, name=row.name, custom=row.member_id is not None)
            for row in order(rows) if query in row.name.casefold()]


def library(db, member, q='', source='all', archived=None):
    if source not in ('all', 'mine') or archived not in (None, 'true', 'false'):
        raise ApiError(422, 'invalid_request')
    if archived == 'true':
        clause = and_(Exercise.member_id == member.id, Exercise.archived_at.is_not(None))
    else:
        clause = and_(Exercise.member_id == member.id if source == 'mine' else scope(member),
                      Exercise.archived_at.is_(None))
    query = q.strip().casefold()
    rows = [row for row in order(db.scalars(select(Exercise).where(clause))) if query in row.name.casefold()]
    performed = last_performed(db, member, [row.id for row in rows]) if rows else {}
    return dict(items=[serialize(row, performed.get(row.id)) for row in rows])


def read(db, member, exercise_id):
    row = get_visible(db, member, exercise_id)
    return serialize(row, last_performed(db, member, [row.id]).get(row.id))


def validate(data, stored_kind=KIND):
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
    for field, allowed in (('muscle_group', MUSCLE_GROUPS), ('equipment', EQUIPMENT)):
        value = data.get(field)
        if value is not None and (not isinstance(value, str) or value not in allowed):
            fields.append(dict(field=field, code='invalid_value'))
    kind = data.get('kind')
    if kind is not None and kind != stored_kind:
        fields.append(dict(field='kind', code='invalid_value'))
    if fields:
        raise ApiError(422, 'invalid_exercise', fields=fields)
    return stored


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
    stored = validate(data)
    key = name_key(stored)
    existing = find_duplicate(db, member, key)
    if existing is not None:
        raise duplicate(existing)
    now = clock.now()
    row = Exercise(member_id=member.id, name=stored, name_key=key, kind=KIND,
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
    stored = validate(data, row.kind)
    key = name_key(stored)
    existing = find_duplicate(db, member, key, exclude=row.id)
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
                WorkoutSessionExercise.exercise_id == exercise_id).limit(1)) is not None)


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
