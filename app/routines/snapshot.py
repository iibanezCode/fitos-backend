"""Copy a routine at session start; subsequent edits never mutate the copy."""
from app.errors import ApiError
from app.models import WorkoutCardioEntry, WorkoutSession, WorkoutSessionExercise, WorkoutSessionSet
from app.routines.service import ordered_exercises


def start_from_routine(db, member, routine, now):
    if routine.member_id != member.id:
        raise ApiError(404, 'not_found')
    session = WorkoutSession(member_id=member.id, routine_id=routine.id, kind=routine.kind,
                             routine_name=routine.name, started_at=now)
    db.add(session)
    db.flush()
    if routine.kind == 'cardio':
        for row in ordered_exercises(db, routine):
            db.add(WorkoutCardioEntry(session_id=session.id, position=row.position, exercise_id=row.exercise_id,
                                      target_duration_s=row.target_duration_s,
                                      target_distance_km=row.target_distance_km))
        db.flush()
        return session
    for row in ordered_exercises(db, routine):
        exercise = WorkoutSessionExercise(session_id=session.id, position=row.position,
                                          exercise_id=row.exercise_id, notes=row.notes)
        db.add(exercise)
        db.flush()
        for position in range(row.target_sets):
            db.add(WorkoutSessionSet(session_exercise_id=exercise.id, position=position,
                                     target_reps=row.target_reps, weight_kg=None, reps=None, completed=False))
    db.flush()
    return session
