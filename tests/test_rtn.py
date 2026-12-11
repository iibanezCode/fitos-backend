from datetime import datetime, timedelta
from uuid import UUID, uuid4
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from app import clock
from app.models import (Member, Routine, RoutineExercise, WorkoutSession,
                        WorkoutSessionExercise, WorkoutSessionSet)
from app.routines.snapshot import start_from_routine
from tests.test_acc_profile import signed_in
from tests.test_auth_session import login


@pytest.fixture
def member_client(client, outbox, seeded):
    signed_in(client, outbox)
    return client


def headers(client):
    return {'X-CSRF-Token': client.cookies['fitos_csrf']}


def body(client, name='Rutina', slugs=('bench-press', 'back-squat', 'plank')):
    catalog = {e['slug']: e['id'] for e in client.get('/api/exercises').json()}
    return {'name': name, 'notes': 'Plan semanal', 'exercises': [
        {'exercise_id': catalog[slug], 'target_sets': i + 1, 'target_reps': 8 + i,
         'notes': f'Nota {i}'} for i, slug in enumerate(slugs)]}


def create(client, name='Rutina'):
    result = client.post('/api/routines', json=body(client, name), headers=headers(client))
    assert result.status_code == 201, result.text
    return result.json()


def test_search_matches_the_spanish_name_ignoring_case(member_client):
    result = member_client.get('/api/exercises', params={'q': 'press'})
    assert result.status_code == 200
    assert 'Press banca' in [e['name'] for e in result.json()]
    assert result.json() == member_client.get('/api/exercises', params={'q': '  PRESS  '}).json()


def test_search_does_not_ignore_accents(member_client):
    def names(q):
        return [e['name'] for e in member_client.get('/api/exercises', params={'q': q}).json()]
    assert 'Extensión de tríceps' not in names('triceps')
    assert 'Extensión de tríceps' in names('TRÍCEPS')


def test_the_seed_has_unique_slugs_and_hides_muscle_and_equipment(member_client):
    rows = member_client.get('/api/exercises').json()
    assert len(rows) == len({r['slug'] for r in rows}) == len({r['id'] for r in rows}) == 60
    assert all(set(r) == {'id', 'slug', 'name', 'custom'} and r['custom'] is False for r in rows)
    assert rows == member_client.get('/api/exercises', params={'q': '  '}).json()


def test_requests_without_a_session_are_unauthenticated(client):
    for method, path in [('get', '/api/exercises'), ('get', '/api/routines'),
                         ('post', '/api/routines'), ('get', f'/api/routines/{uuid4()}'),
                         ('put', f'/api/routines/{uuid4()}'), ('delete', f'/api/routines/{uuid4()}'),
                         ('post', f'/api/routines/{uuid4()}/duplicate'), ('post', f'/api/routines/{uuid4()}/archive'),
                         ('post', f'/api/routines/{uuid4()}/restore')]:
        assert getattr(client, method)(path).status_code == 401


def test_a_member_creates_a_routine(member_client):
    data = body(member_client, '  Fuerza  ')
    result = member_client.post('/api/routines', json=data, headers=headers(member_client))
    assert result.status_code == 201
    routine = result.json()
    assert routine['name'] == 'Fuerza' and routine['notes'] == data['notes']
    assert [{k: e[k] for k in data['exercises'][i]} for i, e in enumerate(routine['exercises'])] == data['exercises']
    assert member_client.get('/api/routines/' + routine['id']).json() == routine
    assert [r['exercise_count'] for r in member_client.get('/api/routines').json()] == [3]


def test_a_routine_needs_an_exercise(member_client, engine):
    data = body(member_client); data['exercises'] = []
    assert member_client.post('/api/routines', json=data, headers=headers(member_client)).status_code == 422
    with Session(engine) as db:
        assert db.query(Routine).count() == 0


def test_a_routine_rejects_unknown_exercises_and_invalid_targets(member_client, engine):
    invalid = []
    data = body(member_client); data['exercises'][0]['exercise_id'] = str(uuid4()); invalid.append((data, 'unknown_exercise'))
    for field, value in [('target_sets', 0), ('target_sets', 21), ('target_sets', 1.5),
                         ('target_sets', True), ('target_reps', 101), ('target_reps', 0)]:
        data = body(member_client); data['exercises'][0][field] = value; invalid.append((data, 'invalid_request'))
    for field, value in [('name', '  '), ('notes', 'x' * 2001), ('exercises', body(member_client)['exercises'] * 14)]:
        data = body(member_client); data[field] = value; invalid.append((data, 'invalid_request'))
    for data, code in invalid:
        result = member_client.post('/api/routines', json=data, headers=headers(member_client))
        assert result.status_code == 422 and result.json()['error']['code'] == code
    with Session(engine) as db:
        assert db.query(Routine).count() == db.query(RoutineExercise).count() == 0
    routine = create(member_client)
    data = body(member_client, 'Invalid edit'); data['exercises'][0]['exercise_id'] = str(uuid4())
    assert member_client.put('/api/routines/' + routine['id'], json=data, headers=headers(member_client)).status_code == 422
    assert member_client.get('/api/routines/' + routine['id']).json() == routine


def test_editing_a_routine_replaces_its_exercises_in_order(member_client, engine):
    routine = create(member_client)
    data = body(member_client, 'Editada', ('plank', 'barbell-row', 'bench-press', 'plank'))
    result = member_client.put('/api/routines/' + routine['id'], json=data, headers=headers(member_client))
    assert result.status_code == 200
    assert [e['exercise_id'] for e in result.json()['exercises']] == [e['exercise_id'] for e in data['exercises']]
    assert member_client.get('/api/routines/' + routine['id']).json() == result.json()
    with Session(engine) as db:
        rows = list(db.scalars(select(RoutineExercise).where(RoutineExercise.routine_id == UUID(routine['id'])).order_by(RoutineExercise.position)))
        assert [r.position for r in rows] == list(range(4))


def test_another_member_s_routine_is_not_found(member_client, client_factory, outbox):
    routine = create(member_client)
    other = client_factory()
    other.post('/api/auth/register', json={'email': 'b@example.com', 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email='b@example.com').status_code == 200
    for method in ('get', 'put'):
        kwargs = {'json': body(member_client), 'headers': headers(other)} if method == 'put' else {}
        result = getattr(other, method)('/api/routines/' + routine['id'], **kwargs)
        assert result.status_code == 404 and result.json()['error']['code'] == 'not_found'
    assert other.get('/api/routines').json() == []
    assert member_client.get('/api/routines/' + routine['id']).json() == routine
    assert member_client.get('/api/routines/' + str(uuid4())).status_code == 404


def test_routine_writes_need_the_csrf_header(member_client):
    data = body(member_client)
    assert member_client.post('/api/routines', json=data).status_code == 403
    routine = create(member_client)
    assert member_client.put('/api/routines/' + routine['id'], json=data).status_code == 403
    assert member_client.put('/api/routines/' + routine['id'], json=data, headers=headers(member_client)).status_code == 200


def snapshot(db, routine_id, now):
    routine = db.get(Routine, UUID(routine_id))
    return start_from_routine(db, db.get(Member, routine.member_id), routine, now)


def snapshot_content(db, session_id):
    session = db.get(WorkoutSession, session_id)
    rows = list(db.scalars(select(WorkoutSessionExercise).where(WorkoutSessionExercise.session_id == session_id).order_by(WorkoutSessionExercise.position)))
    return (session.routine_name, [(r.exercise_id, r.position, r.notes, [
        (s.position, s.target_reps, s.weight_kg, s.reps, s.completed)
        for s in db.scalars(select(WorkoutSessionSet).where(WorkoutSessionSet.session_exercise_id == r.id).order_by(WorkoutSessionSet.position))]) for r in rows])


def test_editing_a_routine_does_not_change_a_finished_session(member_client, engine, fake_clock):
    routine = create(member_client)
    with Session(engine) as db:
        session = snapshot(db, routine['id'], fake_clock.now())
        session.finished_at = fake_clock.now()
        first_set = db.scalar(select(WorkoutSessionSet).order_by(WorkoutSessionSet.id))
        first_set.weight_kg, first_set.reps, first_set.completed = 32.5, 7, True
        db.commit(); session_id = session.id
        before = snapshot_content(db, session_id)
    data = body(member_client, 'Nueva', ('deadlift',))
    assert member_client.put('/api/routines/' + routine['id'], json=data, headers=headers(member_client)).status_code == 200
    with Session(engine) as db:
        assert snapshot_content(db, session_id) == before
        new = snapshot(db, routine['id'], fake_clock.now())
        assert snapshot_content(db, new.id) == ('Nueva', [(UUID(data['exercises'][0]['exercise_id']), 0, 'Nota 0', [(0, 8, None, None, False)])])
        assert len(before[1]) == 3
        assert [len(row[3]) for row in before[1]] == [1, 2, 3]
        assert [[s[1] for s in row[3]] for row in before[1]] == [[8], [9, 9], [10, 10, 10]]


def test_routines_are_ordered_by_last_performed_then_name(member_client, engine, fake_clock):
    routines = {name: create(member_client, name) for name in ('Vieja', 'Z reciente', 'A reciente', 'Z nunca', 'A nunca')}
    with Session(engine) as db:
        for name, days in [('Vieja', 1), ('Z reciente', 3), ('A reciente', 3)]:
            session = snapshot(db, routines[name]['id'], fake_clock.now())
            session.finished_at = fake_clock.now() + timedelta(days=days)
        db.commit()
    hidden = {name: create(member_client, name) for name in ('Archivada', 'Eliminada')}
    with Session(engine) as db:
        snapshot(db, hidden['Archivada']['id'], fake_clock.now()).finished_at = fake_clock.now() + timedelta(days=9)
        db.commit()
    assert member_client.post(f"/api/routines/{hidden['Archivada']['id']}/archive", headers=headers(member_client)).status_code == 200
    assert member_client.delete(f"/api/routines/{hidden['Eliminada']['id']}", headers=headers(member_client)).status_code == 204
    rows = member_client.get('/api/routines').json()
    assert [r['name'] for r in rows] == ['A reciente', 'Z reciente', 'Vieja', 'A nunca', 'Z nunca']
    assert all(r['exercise_count'] == 3 for r in rows)
    assert rows[0]['last_performed_at'].endswith(('Z', '+00:00'))
    assert rows[-1]['last_performed_at'] is rows[-2]['last_performed_at'] is None


def test_a_deleted_session_does_not_count_as_performed(member_client, engine, fake_clock):
    routine = create(member_client)
    with Session(engine) as db:
        snapshot(db, routine['id'], fake_clock.now())
        deleted = snapshot(db, routine['id'], fake_clock.now())
        deleted.finished_at = fake_clock.now() + timedelta(days=2)
        deleted.deleted_at = deleted.finished_at
        db.commit()
    assert member_client.get('/api/routines').json()[0]['last_performed_at'] is None
    with Session(engine) as db:
        finished = snapshot(db, routine['id'], fake_clock.now())
        finished.finished_at = fake_clock.now()
        db.commit()
    value = member_client.get('/api/routines').json()[0]['last_performed_at']
    assert value is not None
    assert clock.aware(datetime.fromisoformat(value.replace('Z', '+00:00'))) == fake_clock.now()
    with Session(engine) as db:
        older = snapshot(db, routine['id'], fake_clock.now() - timedelta(days=1))
        older.finished_at = fake_clock.now() - timedelta(days=1)
        db.commit()
    assert member_client.get('/api/routines').json()[0]['last_performed_at'] == value
