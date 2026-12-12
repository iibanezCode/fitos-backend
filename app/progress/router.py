from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session
from app.auth.deps import current_member
from app.db import get_db
from app.progress import body, cardio, goal, measurements, records, service, target
from app.progress.measurements import raw_body
from app.progress.schemas import (BodyProgress, CardioProgress, ExerciseProgression, ExerciseRef, Goal, Measurement, MeasurementList, Target, TodaySession,
                                  RecordsResponse, TrainingProgress, VolumeResponse, WeekProgress)
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api', tags=['progress'], dependencies=[Depends(csrf_dependency)])


@router.get('/progress/week', response_model=WeekProgress)
def week(member=Depends(current_member), db: Session = Depends(get_db)):
    return service.week_progress(db, member)


@router.get('/sessions/today', response_model=list[TodaySession])
def today(member=Depends(current_member), db: Session = Depends(get_db)):
    return service.todays_sessions(db, member)


BODY = {'required': True, 'content': {'application/json': {'schema': {
    'type': 'object', 'required': ['date', 'weight_kg'],
    'properties': {'date': {'type': 'string', 'format': 'date'},
                   'weight_kg': {'type': 'number'},
                   'waist_cm': {'type': 'number', 'nullable': True},
                   'note': {'type': 'string', 'maxLength': 200, 'nullable': True}}}}}}
EXISTS = {'description': 'measurement_exists'}
INVALID = {'description': 'invalid_measurement'}
MISSING = {'description': 'not_found'}


@router.get('/measurements', response_model=MeasurementList)
def list_measurements(member=Depends(current_member), db: Session = Depends(get_db)):
    return measurements.list_recent(db, member)


@router.post('/measurements', response_model=Measurement, status_code=201,
             openapi_extra={'requestBody': BODY}, responses={409: EXISTS, 422: INVALID})
def create_measurement(raw=Depends(raw_body), member=Depends(current_member),
                       db: Session = Depends(get_db)):
    return measurements.create(db, member, raw)


@router.put('/measurements/{measurement_id}', response_model=Measurement,
            openapi_extra={'requestBody': BODY}, responses={404: MISSING, 409: EXISTS, 422: INVALID})
def update_measurement(measurement_id: str, raw=Depends(raw_body), member=Depends(current_member),
                       db: Session = Depends(get_db)):
    return measurements.update(db, member, measurement_id, raw)


@router.delete('/measurements/{measurement_id}', status_code=204, responses={404: MISSING})
def delete_measurement(measurement_id: str, member=Depends(current_member),
                       db: Session = Depends(get_db)):
    measurements.delete(db, member, measurement_id)
    return Response(status_code=204)


@router.get('/progress/body', response_model=BodyProgress, response_model_by_alias=True)
def body_progress(member=Depends(current_member), db: Session = Depends(get_db)):
    return body.body_summary(db, member)


GOAL_BODY = {'required': True, 'content': {'application/json': {'schema': {
    'type': 'object', 'required': ['weight_kg'],
    'properties': {'weight_kg': {'type': 'number', 'minimum': 20.0, 'maximum': 500.0}}}}}}


@router.put('/body/goal', response_model=Goal, openapi_extra={'requestBody': GOAL_BODY},
            responses={409: {'description': 'no_measurements'}, 422: {'description': 'invalid_goal'}})
def put_goal(raw=Depends(raw_body), member=Depends(current_member), db: Session = Depends(get_db)):
    return goal.put(db, member, raw)


@router.delete('/body/goal', status_code=204)
def delete_goal(member=Depends(current_member), db: Session = Depends(get_db)):
    goal.remove(db, member)
    return Response(status_code=204)


TARGET_BODY = {'required': True, 'content': {'application/json': {'schema': {
    'type': 'object', 'required': ['sessions_per_week'],
    'properties': {'sessions_per_week': {'type': 'integer', 'minimum': 1, 'maximum': 14}}}}}}


@router.get('/training/target', response_model=Target)
def get_target(member=Depends(current_member), db: Session = Depends(get_db)):
    return target.read(db, member)


@router.put('/training/target', response_model=Target, openapi_extra={'requestBody': TARGET_BODY},
            responses={422: {'description': 'invalid_target'}})
def put_target(raw=Depends(raw_body), member=Depends(current_member), db: Session = Depends(get_db)):
    return target.change(db, member, raw)


@router.get('/progress/training', response_model=TrainingProgress)
def training(member=Depends(current_member), db: Session = Depends(get_db)):
    return service.training_progress(db, member)


@router.get('/progress/records', response_model=RecordsResponse)
def progress_records(member=Depends(current_member), db: Session = Depends(get_db)):
    return records.records(db, member)


@router.get('/progress/exercises', response_model=list[ExerciseRef])
def progress_exercises(member=Depends(current_member), db: Session = Depends(get_db)):
    return records.exercise_list(db, member)


@router.get('/progress/exercises/{exercise_id}', response_model=ExerciseProgression,
            responses={404: MISSING})
def progress_exercise(exercise_id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    return records.exercise_progression(db, member, exercise_id)


@router.get('/progress/volume', response_model=VolumeResponse)
def progress_volume(member=Depends(current_member), db: Session = Depends(get_db)):
    return records.weekly_volume(db, member)


@router.get('/progress/cardio', response_model=CardioProgress)
def progress_cardio(member=Depends(current_member), db: Session = Depends(get_db)):
    return cardio.cardio_progress(db, member)
