from sqlalchemy import select, func, delete
from app import clock
from app.errors import ApiError
from app.catalog.service import scope, flags, archived_ids
from app.models import (Exercise, Routine, RoutineExercise, WorkoutSession, WorkoutSessionExercise,
                        WorkoutSessionSet)


def owned(db, member, routine_id):
    routine = db.scalar(select(Routine).where(Routine.id == routine_id, Routine.member_id == member.id, Routine.deleted_at.is_(None)))
    if routine is None:
        raise ApiError(404, 'not_found')
    return routine


def editable(db, member, routine_id):
    routine = owned(db, member, routine_id)
    if routine.archived_at is not None:
        raise ApiError(409, 'routine_archived')
    return routine


def ordered_exercises(db, routine):
    return list(db.scalars(select(RoutineExercise).where(
        RoutineExercise.routine_id == routine.id).order_by(RoutineExercise.position)))


def detail(db, routine):
    exercises = []
    for row in ordered_exercises(db, routine):
        exercise = db.get(Exercise, row.exercise_id)
        exercises.append(dict(exercise_id=row.exercise_id, slug=exercise.slug, name=exercise.name, **flags(exercise),
                              target_sets=row.target_sets, target_reps=row.target_reps, notes=row.notes))
    return dict(id=routine.id, name=routine.name, notes=routine.notes, archived=routine.archived_at is not None,
                exercises=exercises)


def save(db, member, data, routine=None):
    ids = {row.exercise_id for row in data.exercises}
    found = set(db.scalars(select(Exercise.id).where(Exercise.id.in_(ids), scope(member))))
    if found != ids:
        raise ApiError(422, 'unknown_exercise')
    held = {row.exercise_id for row in ordered_exercises(db, routine)} if routine is not None else set()
    added = archived_ids(db, member, [row.exercise_id for row in data.exercises if row.exercise_id not in held])
    if added:
        raise ApiError(422, 'exercise_archived', exercise_ids=[str(identity) for identity in added])
    if routine is None:
        routine = Routine(member_id=member.id, name=data.name, notes=data.notes)
        db.add(routine)
        db.flush()
    else:
        routine.name, routine.notes = data.name, data.notes
        db.execute(delete(RoutineExercise).where(RoutineExercise.routine_id == routine.id))
        db.flush()
    for position, row in enumerate(data.exercises):
        db.add(RoutineExercise(routine_id=routine.id, position=position, **row.model_dump()))
    db.commit()
    return detail(db, routine)


COPY_SUFFIX = ' (copia)'


def duplicate(db, member, routine):
    copy = Routine(member_id=member.id, name=routine.name[:255 - len(COPY_SUFFIX)] + COPY_SUFFIX, notes=routine.notes)
    db.add(copy)
    db.flush()
    for row in ordered_exercises(db, routine):
        db.add(RoutineExercise(routine_id=copy.id, position=row.position, exercise_id=row.exercise_id,
                               target_sets=row.target_sets, target_reps=row.target_reps, notes=row.notes))
    db.commit()
    return detail(db, copy)


def archive(db, routine):
    if routine.archived_at is None:
        routine.archived_at = clock.now()
    db.commit()
    return detail(db, routine)


def restore(db, routine):
    routine.archived_at = None
    db.commit()
    return detail(db, routine)


def delete_routine(db, routine):
    routine.deleted_at = clock.now()
    db.commit()


def last_performed(db, routine_ids):
    rows = db.execute(select(WorkoutSession.routine_id, func.max(WorkoutSession.finished_at)).where(
        WorkoutSession.routine_id.in_(routine_ids), WorkoutSession.finished_at.is_not(None),
        WorkoutSession.deleted_at.is_(None)).group_by(WorkoutSession.routine_id))
    return {routine_id: clock.aware(finished) for routine_id, finished in rows}


def list_routines(db, member, archived=False):
    state = Routine.archived_at.is_not(None) if archived else Routine.archived_at.is_(None)
    routines = list(db.scalars(select(Routine).where(
        Routine.member_id == member.id, Routine.deleted_at.is_(None), state)))
    performed = last_performed(db, [r.id for r in routines])
    counts = dict(db.execute(select(RoutineExercise.routine_id, func.count()).where(
        RoutineExercise.routine_id.in_([r.id for r in routines])).group_by(RoutineExercise.routine_id)).all())
    result = [dict(id=r.id, name=r.name, exercise_count=counts.get(r.id, 0),
                   last_performed_at=performed.get(r.id)) for r in routines]
    result.sort(key=lambda r: (r['last_performed_at'] is None,
                              -r['last_performed_at'].timestamp() if r['last_performed_at'] else 0,
                              r['name'].casefold(), str(r['id'])))
    return result


def from_session(db, member, session_id, name=None):
    session = db.scalar(select(WorkoutSession).where(
        WorkoutSession.id == session_id, WorkoutSession.member_id == member.id,
        WorkoutSession.finished_at.is_not(None), WorkoutSession.deleted_at.is_(None)))
    if session is None:
        raise ApiError(404, 'not_found')
    name = name.strip() if name is not None else ''
    if len(name) > 255:
        raise ApiError(422, 'invalid_name')
    routine = Routine(member_id=member.id, name=name or session.routine_name[:255])
    db.add(routine)
    db.flush()
    rows = db.scalars(select(WorkoutSessionExercise).where(
        WorkoutSessionExercise.session_id == session.id).order_by(WorkoutSessionExercise.position))
    for position, row in enumerate(rows):
        done = list(db.scalars(select(WorkoutSessionSet).where(
            WorkoutSessionSet.session_exercise_id == row.id, WorkoutSessionSet.completed.is_(True)
        ).order_by(WorkoutSessionSet.position)))
        reps = (done[0].reps or done[0].target_reps or 1) if done else 1
        db.add(RoutineExercise(routine_id=routine.id, position=position, exercise_id=row.exercise_id,
                               target_sets=min(20, max(1, len(done))), target_reps=min(100, max(1, reps)),
                               notes=row.notes[:500] if row.notes else None))
    db.commit()
    return detail(db, routine)
