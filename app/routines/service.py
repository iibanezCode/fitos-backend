from sqlalchemy import select, func, delete
from app import clock
from app.errors import ApiError
from app.models import Exercise, Routine, RoutineExercise, WorkoutSession


def owned(db, member, routine_id):
    routine = db.scalar(select(Routine).where(Routine.id == routine_id, Routine.member_id == member.id))
    if routine is None:
        raise ApiError(404, 'not_found')
    return routine


def ordered_exercises(db, routine):
    return list(db.scalars(select(RoutineExercise).where(
        RoutineExercise.routine_id == routine.id).order_by(RoutineExercise.position)))


def detail(db, routine):
    exercises = []
    for row in ordered_exercises(db, routine):
        exercise = db.get(Exercise, row.exercise_id)
        exercises.append(dict(exercise_id=row.exercise_id, slug=exercise.slug, name=exercise.name,
                              target_sets=row.target_sets, target_reps=row.target_reps, notes=row.notes))
    return dict(id=routine.id, name=routine.name, notes=routine.notes, exercises=exercises)


def save(db, member, data, routine=None):
    ids = {row.exercise_id for row in data.exercises}
    found = set(db.scalars(select(Exercise.id).where(Exercise.id.in_(ids))))
    if found != ids:
        raise ApiError(422, 'unknown_exercise')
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


def last_performed(db, routine_ids):
    rows = db.execute(select(WorkoutSession.routine_id, func.max(WorkoutSession.finished_at)).where(
        WorkoutSession.routine_id.in_(routine_ids), WorkoutSession.finished_at.is_not(None),
        WorkoutSession.deleted_at.is_(None)).group_by(WorkoutSession.routine_id))
    return {routine_id: clock.aware(finished) for routine_id, finished in rows}


def list_routines(db, member):
    routines = list(db.scalars(select(Routine).where(Routine.member_id == member.id)))
    performed = last_performed(db, [r.id for r in routines])
    counts = dict(db.execute(select(RoutineExercise.routine_id, func.count()).where(
        RoutineExercise.routine_id.in_([r.id for r in routines])).group_by(RoutineExercise.routine_id)).all())
    result = [dict(id=r.id, name=r.name, exercise_count=counts.get(r.id, 0),
                   last_performed_at=performed.get(r.id)) for r in routines]
    result.sort(key=lambda r: (r['last_performed_at'] is None,
                              -r['last_performed_at'].timestamp() if r['last_performed_at'] else 0,
                              r['name'].casefold(), str(r['id'])))
    return result
