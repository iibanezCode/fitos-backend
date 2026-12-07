from collections import defaultdict, deque
from fastapi.encoders import jsonable_encoder
from sqlalchemy import select, update, delete
from sqlalchemy.exc import IntegrityError
from app import clock
from app.errors import ApiError
from app.models import Exercise, WorkoutSession, WorkoutSessionExercise, WorkoutSessionSet
from app.routines.service import owned
from app.routines.snapshot import start_from_routine
from app.workouts.schemas import DraftResponse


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
    for row in ordered_exercises(db, draft):
        catalog = db.get(Exercise, row.exercise_id)
        exercises.append(dict(exercise_id=row.exercise_id, slug=catalog.slug, name=catalog.name,
                              notes=row.notes, sets=[dict(weight_kg=s.weight_kg, reps=s.reps,
                              target_reps=s.target_reps, completed=s.completed) for s in ordered_sets(db, row)]))
    return DraftResponse(id=draft.id, routine_id=draft.routine_id, routine_name=draft.routine_name,
                         started_at=clock.aware(draft.started_at), version=draft.version, exercises=exercises)


def conflict(db, draft, code):
    raise ApiError(409, code, draft=jsonable_encoder(detail(db, draft)))


def start(db, member, routine_id):
    routine = owned(db, member, routine_id)
    draft = current_draft(db, member)
    if draft is not None:
        conflict(db, draft, 'draft_exists')
    try:
        draft = start_from_routine(db, member, routine, clock.now())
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
    ids = select(WorkoutSessionExercise.id).where(WorkoutSessionExercise.session_id == draft.id)
    db.execute(delete(WorkoutSessionSet).where(WorkoutSessionSet.session_exercise_id.in_(ids)))
    db.execute(delete(WorkoutSessionExercise).where(WorkoutSessionExercise.session_id == draft.id))


def discard(db, member):
    draft = current_draft(db, member)
    if draft is not None:
        delete_children(db, draft)
        db.delete(draft)
    db.commit()


def save(db, member, data):
    draft = current_draft(db, member)
    if draft is None:
        raise ApiError(404, 'not_found')
    ids = {row.exercise_id for row in data.exercises}
    found = set(db.scalars(select(Exercise.id).where(Exercise.id.in_(ids))))
    if found != ids:
        raise ApiError(422, 'unknown_exercise')
    result = db.execute(update(WorkoutSession).where(
        WorkoutSession.id == draft.id, WorkoutSession.draft_of == member.id,
        WorkoutSession.version == data.base_version).values(version=WorkoutSession.version + 1)
        .execution_options(synchronize_session=False))
    if result.rowcount != 1:
        db.rollback()
        saved = current_draft(db, member)
        if saved is None:
            raise ApiError(404, 'not_found')
        conflict(db, saved, 'version_conflict')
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
