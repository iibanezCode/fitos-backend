from collections import defaultdict, deque
from fastapi.encoders import jsonable_encoder
from sqlalchemy import select, update, delete
from sqlalchemy.exc import IntegrityError
from app import clock
from app.errors import ApiError
from app.catalog.service import scope, flags, get_visible, archived_ids
from app.models import Exercise, WorkoutCardioEntry, WorkoutSession, WorkoutSessionExercise, WorkoutSessionSet
from app.routines.service import owned
from app.routines.snapshot import start_from_routine
from app.workouts import cardio
from app.workouts.schemas import DraftResponse

MONTHS = ('ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic')
NAME_MAX = 80


def current_draft(db, member):
    return db.scalar(select(WorkoutSession).where(WorkoutSession.draft_of == member.id))


def ordered_exercises(db, draft):
    return list(db.scalars(select(WorkoutSessionExercise).where(
        WorkoutSessionExercise.session_id == draft.id).order_by(WorkoutSessionExercise.position)))


def ordered_sets(db, exercise):
    return list(db.scalars(select(WorkoutSessionSet).where(
        WorkoutSessionSet.session_exercise_id == exercise.id).order_by(WorkoutSessionSet.position)))


def detail(db, draft):
    exercises = []
    entries = cardio.draft_entries(db, draft) if draft.kind == 'cardio' else []
    for row in ([] if draft.kind == 'cardio' else ordered_exercises(db, draft)):
        catalog = db.get(Exercise, row.exercise_id)
        exercises.append(dict(exercise_id=row.exercise_id, slug=catalog.slug, name=catalog.name, **flags(catalog),
                              notes=row.notes, sets=[dict(weight_kg=s.weight_kg, reps=s.reps,
                              target_reps=s.target_reps, completed=s.completed) for s in ordered_sets(db, row)]))
    return DraftResponse(id=draft.id, kind=draft.kind, server_now=clock.now(), entries=entries, routine_id=draft.routine_id, routine_name=draft.routine_name,
                         free=draft.routine_id is None, started_at=clock.aware(draft.started_at), version=draft.version, exercises=exercises)


def conflict(db, draft, code):
    raise ApiError(409, code, draft=jsonable_encoder(detail(db, draft)))


def clean_name(value):
    name = value.strip()
    if not 1 <= len(name) <= NAME_MAX:
        raise ApiError(422, 'invalid_name')
    return name


def default_name(member, now, prefix='Entreno'):
    from app.progress.service import local_zone
    local = clock.aware(now).astimezone(local_zone(member))
    return f'{prefix} {local.day} {MONTHS[local.month - 1]}'


def start(db, member, data):
    if data.routine_id is not None and (data.name is not None or data.kind is not None):
        raise ApiError(422, 'invalid_start')
    if data.kind not in (None, 'strength', 'cardio'):
        raise ApiError(422, 'invalid_start')
    kind = data.kind or 'strength'
    routine = None
    name = None
    if data.routine_id is not None:
        routine = owned(db, member, data.routine_id)
        if routine.archived_at is not None:
            raise ApiError(409, 'routine_archived')
    elif data.name is not None and data.name.strip():
        name = clean_name(data.name)
    draft = current_draft(db, member)
    if draft is not None:
        conflict(db, draft, 'draft_exists')
    now = clock.now()
    try:
        if routine is not None:
            draft = start_from_routine(db, member, routine, now)
        else:
            draft = WorkoutSession(member_id=member.id, routine_id=None, started_at=now, kind=kind,
                                   routine_name=name or default_name(member, now, 'Cardio' if kind == 'cardio' else 'Entreno'))
            db.add(draft)
            db.flush()
        draft.draft_of = member.id
        db.commit()
    except IntegrityError:
        db.rollback()
        winner = current_draft(db, member)
        if winner is None:
            raise
        conflict(db, winner, 'draft_exists')
    return detail(db, draft)


def delete_children(db, draft):
    db.execute(delete(WorkoutCardioEntry).where(WorkoutCardioEntry.session_id == draft.id))
    ids = select(WorkoutSessionExercise.id).where(WorkoutSessionExercise.session_id == draft.id)
    db.execute(delete(WorkoutSessionSet).where(WorkoutSessionSet.session_exercise_id.in_(ids)))
    db.execute(delete(WorkoutSessionExercise).where(WorkoutSessionExercise.session_id == draft.id))


def discard(db, member):
    draft = current_draft(db, member)
    if draft is not None:
        delete_children(db, draft)
        db.delete(draft)
    db.commit()


def bump(db, member, draft, base_version, **values):
    """Raise the version of the draft if it still is `base_version`, else answer the conflict."""
    result = db.execute(update(WorkoutSession).where(
        WorkoutSession.id == draft.id, WorkoutSession.draft_of == member.id,
        WorkoutSession.version == base_version).values(version=WorkoutSession.version + 1, **values)
        .execution_options(synchronize_session=False))
    if result.rowcount != 1:
        db.rollback()
        saved = current_draft(db, member)
        if saved is None:
            raise ApiError(404, 'not_found')
        conflict(db, saved, 'version_conflict')


def timer(db, member, data):
    return cardio.timer(db, member, data)


def save(db, member, data):
    draft = current_draft(db, member)
    if draft is None:
        raise ApiError(404, 'not_found')
    if draft.kind == 'cardio':
        return cardio.save_draft(db, member, draft, data)
    if data.entries is not None:
        raise ApiError(422, 'draft_kind_mismatch')
    if data.exercises is None:
        raise ApiError(422, 'invalid_request')
    name = None
    if data.name is not None:
        if draft.routine_id is not None:
            raise ApiError(422, 'name_not_editable')
        name = clean_name(data.name)
    ids = {row.exercise_id for row in data.exercises}
    found = {row.id: row for row in db.scalars(select(Exercise).where(Exercise.id.in_(ids), scope(member)))}
    if set(found) != ids:
        raise ApiError(422, 'unknown_exercise')
    held = {row.exercise_id for row in ordered_exercises(db, draft)}
    added = archived_ids(db, member, [row.exercise_id for row in data.exercises if row.exercise_id not in held])
    if added:
        raise ApiError(422, 'exercise_archived', exercise_ids=[str(identity) for identity in added])
    wrong = [identity for identity in dict.fromkeys(row.exercise_id for row in data.exercises)
             if found[identity].kind == 'cardio']
    if wrong:
        raise ApiError(422, 'wrong_kind', exercise_ids=[str(identity) for identity in wrong])
    bump(db, member, draft, data.base_version, **({'routine_name': name} if name is not None else {}))
    targets = defaultdict(deque)
    for row in ordered_exercises(db, draft):
        targets[row.exercise_id].append([s.target_reps for s in ordered_sets(db, row)])
    delete_children(db, draft)
    for position, row in enumerate(data.exercises):
        previous = targets[row.exercise_id].popleft() if targets[row.exercise_id] else []
        exercise = WorkoutSessionExercise(session_id=draft.id, position=position,
                                          exercise_id=row.exercise_id, notes=row.notes)
        db.add(exercise)
        db.flush()
        for index, item in enumerate(row.sets):
            db.add(WorkoutSessionSet(session_exercise_id=exercise.id, position=index,
                                     target_reps=previous[index] if index < len(previous) else None,
                                     **item.model_dump()))
    db.commit()
    db.refresh(draft)
    return detail(db, draft)


def finished_detail(db, session):
    exercises = []
    for row in ordered_exercises(db, session):
        catalog = db.get(Exercise, row.exercise_id)
        exercises.append(dict(exercise_id=row.exercise_id, slug=catalog.slug, name=catalog.name, **flags(catalog),
                              notes=row.notes, sets=[dict(weight_kg=float(s.weight_kg), reps=s.reps)
                              for s in ordered_sets(db, row)]))
    return dict(id=session.id, routine_id=session.routine_id, routine_name=session.routine_name,
                started_at=clock.aware(session.started_at), finished_at=clock.aware(session.finished_at),
                exercises=exercises)


def finish(db, member, data):
    from app.progress.records import new_records
    from decimal import Decimal, ROUND_HALF_UP
    draft = current_draft(db, member)
    if draft is None:
        raise ApiError(404, 'not_found')
    if draft.kind == 'cardio':
        return cardio.finish_draft(db, member, draft, data)
    if draft.version != data.base_version:
        conflict(db, draft, 'version_conflict')
    kept = []
    volume = Decimal('0')
    count = 0
    for exercise_index, row in enumerate(ordered_exercises(db, draft)):
        sets = []
        for set_index, item in enumerate(ordered_sets(db, row)):
            if not item.completed:
                continue
            if item.reps is None or item.reps < 1:
                raise ApiError(422, 'invalid_set', exercise_index=exercise_index,
                               set_index=set_index, reason='reps')
            if item.weight_kg is None or item.weight_kg < 0:
                raise ApiError(422, 'invalid_set', exercise_index=exercise_index,
                               set_index=set_index, reason='load')
            sets.append(item)
            count += 1
            volume += item.weight_kg * item.reps
        kept.append((row, sets))
    if count == 0:
        raise ApiError(422, 'no_completed_set')
    finished_at = clock.now()
    result = db.execute(update(WorkoutSession).where(
        WorkoutSession.id == draft.id, WorkoutSession.draft_of == member.id,
        WorkoutSession.version == data.base_version).values(
            finished_at=finished_at, draft_of=None, version=WorkoutSession.version + 1
        ).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        db.rollback()
        saved = current_draft(db, member)
        if saved is None:
            raise ApiError(404, 'not_found')
        conflict(db, saved, 'version_conflict')
    for row, sets in kept:
        existing = ordered_sets(db, row)
        if not sets:
            db.execute(delete(WorkoutSessionSet).where(WorkoutSessionSet.session_exercise_id == row.id))
            db.delete(row)
        else:
            for item in existing:
                if item not in sets:
                    db.delete(item)
            for position, item in enumerate(sets):
                item.position = position
    for position, (row, sets) in enumerate((pair for pair in kept if pair[1])):
        row.position = position
    db.commit()
    db.refresh(draft)
    duration = max(0, int((clock.aware(draft.finished_at) - clock.aware(draft.started_at)).total_seconds()))
    return dict(session=finished_detail(db, draft), summary=dict(kind='strength', duration_s=duration, sets=count,
                volume_kg=float(volume.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)),
                new_records=new_records(db, member, draft.id)))


def last_time(db, member, exercise_id):
    exercise = get_visible(db, member, exercise_id)
    if exercise.kind == 'cardio':
        raise ApiError(404, 'not_found')
    exercise_id = exercise.id
    session = db.scalar(select(WorkoutSession).join(WorkoutSessionExercise,
        WorkoutSessionExercise.session_id == WorkoutSession.id).where(
        WorkoutSession.member_id == member.id, WorkoutSession.finished_at.is_not(None),
        WorkoutSession.deleted_at.is_(None), WorkoutSessionExercise.exercise_id == exercise_id
    ).order_by(WorkoutSession.finished_at.desc(), WorkoutSession.id.desc()).limit(1))
    if session is None:
        return None
    row = db.scalar(select(WorkoutSessionExercise).where(
        WorkoutSessionExercise.session_id == session.id,
        WorkoutSessionExercise.exercise_id == exercise_id
    ).order_by(WorkoutSessionExercise.position).limit(1))
    return dict(sets=[dict(weight_kg=float(item.weight_kg), reps=item.reps)
                      for item in ordered_sets(db, row)],
                performed_at=clock.aware(session.finished_at))


def log_cardio(db, member, body):
    from app.progress.measurements import INVALID
    if body is INVALID:
        raise ApiError(422, 'invalid_request')
    return cardio.cardio_response(db, cardio.log_by_hand(db, member, body))
