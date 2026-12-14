"""Read-only client data for a professional, one function per granted scope.

Every body is an explicit allowlist: no recipe, note, handle, profile or email is ever copied in.
"""
from datetime import timedelta
from sqlalchemy import func, select
from app import clock
from app.history.service import duration, rounded, visible
from app.models import (BodyMeasurement, Exercise, Member, NutritionEntry, Routine, WorkoutCardioEntry, WorkoutSession,
                        WorkoutSessionExercise)
from app.nutrition.targets import active_target
from app.pro.service import NO_NAME, grants_of, iso
from app.progress import records as progress_records, streak
from app.progress.measurements import local_today
from app.routines.service import ordered_exercises
from app.workouts.cardio import cardio_figures, km, pace
from app.workouts.service import ordered_sets

SESSION_LIMIT = 50
NUTRITION_DAYS = 30
TREND_DAYS = 90


def client_of(db, relation):
    return db.get(Member, relation.member_id)


def number(value):
    return None if value is None else float(value)


def target_body(row):
    if row is None:
        return None
    return {'calories': number(row.kcal), 'protein': number(row.protein), 'carbs': number(row.carbs),
            'fat': number(row.fat), 'fiber': number(row.fiber)}


def current_target(db, client):
    return target_body(active_target(db, client, local_today(client)))


# Summary

def training_summary(db, client):
    last = db.scalar(select(func.max(WorkoutSession.started_at)).where(
        WorkoutSession.member_id == client.id, *visible()))
    since = clock.now() - timedelta(days=30)
    count = db.scalar(select(func.count()).select_from(WorkoutSession).where(
        WorkoutSession.member_id == client.id, WorkoutSession.started_at >= since, *visible()))
    return {'last_session_at': iso(last), 'sessions_last_30_days': count}


def nutrition_summary(db, client):
    today = local_today(client)
    logged = db.scalar(select(func.count(func.distinct(NutritionEntry.date))).where(
        NutritionEntry.member_id == client.id, NutritionEntry.date > today - timedelta(days=7),
        NutritionEntry.date <= today))
    return {'target': current_target(db, client), 'days_logged_last_7': logged}


def latest_measurement(db, client):
    return db.scalars(select(BodyMeasurement).where(BodyMeasurement.member_id == client.id)
                      .order_by(BodyMeasurement.date.desc()).limit(1)).first()


def progress_summary(db, client):
    latest = latest_measurement(db, client)
    waist = db.scalars(select(BodyMeasurement).where(
        BodyMeasurement.member_id == client.id, BodyMeasurement.waist_cm.is_not(None))
        .order_by(BodyMeasurement.date.desc()).limit(1)).first()
    return {'latest_weight': None if latest is None else number(latest.weight_kg),
            'latest_waist': None if waist is None else number(waist.waist_cm),
            'streak_weeks': streak.streak(db, client)[0]}


def summary(db, relation):
    client = client_of(db, relation)
    scopes = grants_of(db, relation)
    body = {'client': {'id': str(client.id), 'name': client.display_name or NO_NAME}, 'scopes': scopes}
    for scope, build in (('training', training_summary), ('nutrition', nutrition_summary),
                         ('progress', progress_summary)):
        if scope in scopes:
            body[scope] = build(db, client)
    return body


# Training

def session_body(db, session):
    base = {'id': str(session.id), 'kind': session.kind, 'routine_name': session.routine_name,
            'started_at': iso(session.started_at), 'finished_at': iso(session.finished_at)}
    if session.kind == 'cardio':
        length, distance, rhythm = cardio_figures(db, [session.id]).get(session.id, (0, None, None))
        entries = db.scalars(select(WorkoutCardioEntry).where(
            WorkoutCardioEntry.session_id == session.id).order_by(WorkoutCardioEntry.position))
        return dict(base, duration_s=length, sets=None, volume_kg=None, distance_km=distance, pace_s_per_km=rhythm,
                    exercises=[],
                    entries=[{'name': db.get(Exercise, e.exercise_id).name, 'duration_s': e.duration_s,
                              'distance_km': km(e.distance_km), 'avg_hr': e.avg_hr,
                              'pace_s_per_km': pace(e.duration_s, e.distance_km)} for e in entries])
    exercises, sets, volume = [], 0, 0
    for row in db.scalars(select(WorkoutSessionExercise).where(
            WorkoutSessionExercise.session_id == session.id).order_by(WorkoutSessionExercise.position)):
        stored = ordered_sets(db, row)
        load = sum((s.weight_kg or 0) * (s.reps or 0) for s in stored)
        sets += len(stored)
        volume += load
        exercises.append({'name': db.get(Exercise, row.exercise_id).name, 'volume_kg': rounded(load),
                          'sets': [{'weight_kg': number(s.weight_kg), 'reps': s.reps} for s in stored]})
    return dict(base, duration_s=duration(session), sets=sets, volume_kg=rounded(volume), distance_km=None,
                pace_s_per_km=None, exercises=exercises, entries=[])


def routine_body(db, routine):
    return {'id': str(routine.id), 'name': routine.name, 'kind': routine.kind,
            'exercises': [{'name': db.get(Exercise, r.exercise_id).name, 'target_sets': r.target_sets,
                           'target_reps': r.target_reps, 'target_duration_s': r.target_duration_s,
                           'target_distance_km': number(r.target_distance_km)}
                          for r in ordered_exercises(db, routine)]}


def training(db, client):
    sessions = db.scalars(select(WorkoutSession).where(WorkoutSession.member_id == client.id, *visible())
                          .order_by(WorkoutSession.started_at.desc(), WorkoutSession.id.desc()).limit(SESSION_LIMIT))
    routines = db.scalars(select(Routine).where(
        Routine.member_id == client.id, Routine.deleted_at.is_(None), Routine.archived_at.is_(None))
        .order_by(Routine.created_at, Routine.id))
    weeks = progress_records.weekly_volume(db, client)['weeks']
    return {'sessions': [session_body(db, s) for s in sessions],
            'routines': [routine_body(db, r) for r in routines],
            'weekly_volume': [{'week_start': w['week_start'].isoformat(), 'sessions': w['sessions'],
                               'volume_kg': w['volume_kg']} for w in weeks]}


# Nutrition

def nutrition(db, client):
    today = local_today(client)
    rows = db.execute(select(NutritionEntry.date, func.sum(NutritionEntry.kcal), func.sum(NutritionEntry.protein),
                             func.sum(NutritionEntry.carbs), func.sum(NutritionEntry.fat))
                      .where(NutritionEntry.member_id == client.id,
                             NutritionEntry.date > today - timedelta(days=NUTRITION_DAYS),
                             NutritionEntry.date <= today)
                      .group_by(NutritionEntry.date).order_by(NutritionEntry.date.desc())).all()
    return {'days': [{'date': d.isoformat(), 'calories': number(k), 'protein': number(p), 'carbs': number(c),
                      'fat': number(f)} for d, k, p, c, f in rows],
            'target': current_target(db, client)}


# Progress

def progress(db, client):
    today = local_today(client)
    rows = list(db.scalars(select(BodyMeasurement).where(
        BodyMeasurement.member_id == client.id, BodyMeasurement.date > today - timedelta(days=TREND_DAYS),
        BodyMeasurement.date <= today).order_by(BodyMeasurement.date)))
    stored = progress_records.records(db, client)
    return {'weight_trend': [{'date': r.date.isoformat(), 'weight_kg': number(r.weight_kg)} for r in rows],
            'waist_trend': [{'date': r.date.isoformat(), 'waist_cm': number(r.waist_cm)}
                            for r in rows if r.waist_cm is not None],
            'records': {'exercises': [{'name': e['name'], 'weight_kg': e['weight_kg'], 'reps': e['reps'],
                                      'date': e['date'].isoformat()} for e in stored['exercises']],
                        'best_session': None if stored['best_session'] is None else {
                            'routine_name': stored['best_session']['routine_name'],
                            'volume_kg': stored['best_session']['volume_kg'],
                            'date': stored['best_session']['date'].isoformat()},
                        'longest_streak_weeks': stored['longest_streak_weeks']},
            'streak_weeks': streak.streak(db, client)[0]}
