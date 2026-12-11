from datetime import datetime, timedelta
from uuid import UUID, uuid4
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from app import clock
from app.models import (Exercise, Member, Routine, RoutineExercise, WorkoutCardioEntry, WorkoutSession,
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
    assert all(set(r) == {'id', 'slug', 'name', 'kind', 'custom'} and r['custom'] is False for r in rows)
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


def ex_id(client, name):
    return next(e['id'] for e in client.get('/api/exercises', params={'q': name}).json() if e['name'] == name)


def finished(engine, member_email, name, items, clock_now, routine_id=None, finished_at=True):
    """items: [(exercise_id, [(reps, completed)], note)]; returns the session id."""
    with Session(engine) as db:
        member = db.scalar(select(Member).where(Member.email == member_email))
        session = WorkoutSession(member_id=member.id, routine_id=routine_id, routine_name=name,
                                 started_at=clock_now, finished_at=clock_now if finished_at else None)
        db.add(session)
        db.flush()
        for position, (exercise_id, sets, note) in enumerate(items):
            row = WorkoutSessionExercise(session_id=session.id, position=position,
                                         exercise_id=UUID(exercise_id), notes=note)
            db.add(row)
            db.flush()
            for index, (reps, completed) in enumerate(sets):
                db.add(WorkoutSessionSet(session_exercise_id=row.id, position=index, weight_kg=60, reps=reps,
                                         completed=completed))
        db.commit()
        return session.id


def save_as_routine(client, session_id, **json):
    return client.post(f'/api/sessions/{session_id}/routine', json=json or None, headers=headers(client))


def member_email(engine):
    with Session(engine) as db:
        return db.scalar(select(Member.email))


def test_a_free_session_is_saved_as_a_routine(member_client, engine, fake_clock):
    bench, row, pendlay = (ex_id(member_client, n) for n in ('Press banca', 'Remo con barra', 'Press banca inclinado'))
    session_id = finished(engine, member_email(engine), 'Pecho y espalda', [
        (bench, [(5, True), (5, True), (9, False)], 'Calentar'), (row, [(8, True)], None), (pendlay, [(10, True)], None)],
        fake_clock.now())
    result = save_as_routine(member_client, session_id)
    assert result.status_code == 201, result.text
    routine = result.json()
    assert routine['name'] == 'Pecho y espalda' and routine['archived'] is False and routine['notes'] is None
    assert [(e['exercise_id'], e['target_sets'], e['target_reps'], e['notes']) for e in routine['exercises']] == [
        (bench, 2, 5, 'Calentar'), (row, 1, 8, None), (pendlay, 1, 10, None)]
    listed = next(r for r in member_client.get('/api/routines').json() if r['id'] == routine['id'])
    assert listed['last_performed_at'] is None and listed['exercise_count'] == 3
    with Session(engine) as db:
        assert db.get(WorkoutSession, session_id).routine_id is None


def test_the_routine_name_can_be_chosen(member_client, engine, fake_clock):
    bench = ex_id(member_client, 'Press banca')
    session_id = finished(engine, member_email(engine), 'Entreno 11 dic', [(bench, [(5, True)], None)], fake_clock.now())
    assert save_as_routine(member_client, session_id, name='  Torso libre ').json()['name'] == 'Torso libre'
    assert save_as_routine(member_client, session_id, name='   ').json()['name'] == 'Entreno 11 dic'
    before = len(member_client.get('/api/routines').json())
    result = save_as_routine(member_client, session_id, name='x' * 256)
    assert result.status_code == 422 and result.json()['error']['code'] == 'invalid_name'
    assert len(member_client.get('/api/routines').json()) == before


def test_a_repeated_exercise_keeps_its_items(member_client, engine, fake_clock):
    bench, row = ex_id(member_client, 'Press banca'), ex_id(member_client, 'Remo con barra')
    session_id = finished(engine, member_email(engine), 'Repetido', [
        (bench, [(5, True)], None), (row, [(8, True)], None), (bench, [(8, True), (8, True)], None)], fake_clock.now())
    routine = save_as_routine(member_client, session_id).json()
    assert [(e['exercise_id'], e['target_sets'], e['target_reps']) for e in routine['exercises']] == [
        (bench, 1, 5), (row, 1, 8), (bench, 2, 8)]


def test_only_the_own_finished_sessions_can_become_routines(member_client, client_factory, outbox, engine, fake_clock):
    bench = ex_id(member_client, 'Press banca')
    email = member_email(engine)
    other = client_factory()
    other.post('/api/auth/register', json={'email': 'b@example.com', 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email='b@example.com').status_code == 200
    foreign = finished(engine, 'b@example.com', 'Ajena', [(bench, [(5, True)], None)], fake_clock.now())
    deleted = finished(engine, email, 'Borrada', [(bench, [(5, True)], None)], fake_clock.now())
    draft = finished(engine, email, 'Borrador', [(bench, [(5, False)], None)], fake_clock.now(), finished_at=False)
    with Session(engine) as db:
        db.get(WorkoutSession, deleted).deleted_at = fake_clock.now()
        db.commit()
    for identity in (foreign, deleted, draft, uuid4()):
        result = save_as_routine(member_client, identity)
        assert result.status_code == 404 and result.json()['error']['code'] == 'not_found'
    assert member_client.get('/api/routines').json() == []


def test_an_archived_exercise_does_not_block_the_routine(member_client, engine, fake_clock):
    custom = member_client.post('/api/exercises', json={'name': 'Remo propio'}, headers=headers(member_client)).json()['id']
    session_id = finished(engine, member_email(engine), 'Con archivado', [(custom, [(10, True)], None)], fake_clock.now())
    with Session(engine) as db:
        db.get(Exercise, UUID(custom)).archived_at = fake_clock.now()
        db.commit()
    result = save_as_routine(member_client, session_id)
    assert result.status_code == 201, result.text
    item = result.json()['exercises'][0]
    assert item['exercise_id'] == custom and item['archived'] is True and item['custom'] is True


def cardio_id(client, name):
    return next(e['id'] for e in client.get('/api/exercises', params={'q': name, 'kind': 'cardio'}).json() if e['name'] == name)


def cardio_body(client, name='Rodaje suave', items=None):
    running, walking = cardio_id(client, 'Correr'), cardio_id(client, 'Caminar')
    return {'name': name, 'kind': 'cardio', 'exercises': items if items is not None else [
        {'exercise_id': running, 'target_duration_s': 1800, 'target_distance_km': 5},
        {'exercise_id': walking, 'target_duration_s': 600}]}


def post_routine(client, data):
    return client.post('/api/routines', json=data, headers=headers(client))


def error(result, status=422):
    assert result.status_code == status, result.text
    return result.json()['error']


def test_a_member_creates_a_cardio_routine(member_client):
    strength = create(member_client, 'Fuerza')
    running, walking = cardio_id(member_client, 'Correr'), cardio_id(member_client, 'Caminar')
    result = post_routine(member_client, cardio_body(member_client))
    assert result.status_code == 201, result.text
    routine = result.json()
    assert routine['name'] == 'Rodaje suave' and routine['kind'] == 'cardio'
    assert [(e['exercise_id'], e['name'], e['target_duration_s'], e['target_distance_km'],
             e['target_sets'], e['target_reps']) for e in routine['exercises']] == [
        (running, 'Correr', 1800, 5.0, None, None), (walking, 'Caminar', 600, None, None, None)]
    assert member_client.get('/api/routines/' + routine['id']).json() == routine
    listed = {r['id']: r for r in member_client.get('/api/routines').json()}
    assert listed[routine['id']]['kind'] == 'cardio' and listed[routine['id']]['exercise_count'] == 2
    assert listed[strength['id']]['kind'] == 'strength' and strength['kind'] == 'strength'
    assert [(e['target_duration_s'], e['target_distance_km']) for e in strength['exercises']] == [(None, None)] * 3


def test_a_cardio_item_needs_a_valid_target(member_client, engine):
    running = cardio_id(member_client, 'Correr')
    ok = {'exercise_id': running, 'target_duration_s': 600}
    for item, field_codes in [
            ({'exercise_id': running}, [('target_duration_s', 'required'), ('target_distance_km', 'required')]),
            ({'exercise_id': running, 'target_duration_s': 59}, [('target_duration_s', 'range')]),
            ({'exercise_id': running, 'target_duration_s': 86401}, [('target_duration_s', 'range')]),
            ({'exercise_id': running, 'target_distance_km': 0}, [('target_distance_km', 'range')]),
            ({'exercise_id': running, 'target_distance_km': 1000.01}, [('target_distance_km', 'range')]),
            ({'exercise_id': running, 'target_distance_km': 5.123}, [('target_distance_km', 'decimals')])]:
        data = cardio_body(member_client, items=[ok, item])
        failure = error(post_routine(member_client, data))
        assert failure['code'] == 'invalid_target' and failure['item_index'] == 1
        assert [(f['field'], f['code']) for f in failure['fields']] == field_codes
    assert post_routine(member_client, cardio_body(member_client, items=[
        {'exercise_id': running, 'target_duration_s': 60, 'target_distance_km': 1000}])).status_code == 201
    with Session(engine) as db:
        assert db.query(Routine).count() == 1 and db.query(RoutineExercise).count() == 1


def test_a_routine_accepts_only_exercises_of_its_kind(member_client, engine):
    bench, running = ex_id(member_client, 'Press banca'), cardio_id(member_client, 'Correr')
    wrong_cardio = cardio_body(member_client, items=[{'exercise_id': bench, 'target_duration_s': 600}])
    failure = error(post_routine(member_client, wrong_cardio))
    assert failure['code'] == 'wrong_kind' and failure['exercise_ids'] == [bench]
    wrong_strength = body(member_client, 'Fuerza'); wrong_strength['exercises'][0]['exercise_id'] = running
    failure = error(post_routine(member_client, wrong_strength))
    assert failure['code'] == 'wrong_kind' and failure['exercise_ids'] == [running]
    with Session(engine) as db:
        assert db.query(Routine).count() == 0
    cardio = post_routine(member_client, cardio_body(member_client)).json()
    strength = create(member_client, 'Fuerza')
    assert error(member_client.put('/api/routines/' + cardio['id'], json=wrong_cardio, headers=headers(member_client)))['code'] == 'wrong_kind'
    assert error(member_client.put('/api/routines/' + strength['id'], json=wrong_strength, headers=headers(member_client)))['code'] == 'wrong_kind'
    assert member_client.get('/api/routines/' + cardio['id']).json() == cardio
    assert member_client.get('/api/routines/' + strength['id']).json() == strength
    default = body(member_client, 'Sin tipo')
    created = post_routine(member_client, default)
    assert created.status_code == 201 and created.json()['kind'] == 'strength'
    email = member_email(engine)
    with Session(engine) as db:
        member = db.scalar(select(Member).where(Member.email == email))
        archived = Exercise(member_id=member.id, name='Pista', name_key='pista', kind='cardio',
                            archived_at=clock.now())
        db.add(archived)
        db.commit()
        archived_id = str(archived.id)
    default['exercises'][0]['exercise_id'] = archived_id
    failure = error(post_routine(member_client, default))
    assert failure['code'] == 'exercise_archived' and failure['exercise_ids'] == [archived_id]


def test_the_kind_of_a_routine_cannot_change_and_a_duplicate_keeps_it(member_client, engine):
    routine = post_routine(member_client, cardio_body(member_client)).json()
    changed = cardio_body(member_client)
    changed['kind'] = 'strength'
    assert error(member_client.put('/api/routines/' + routine['id'], json=changed, headers=headers(member_client)))['code'] == 'kind_not_editable'
    assert member_client.get('/api/routines/' + routine['id']).json() == routine
    changed['kind'] = 'yoga'
    assert error(post_routine(member_client, changed))['code'] == 'invalid_kind'
    same = cardio_body(member_client, name='Rodaje largo')
    result = member_client.put('/api/routines/' + routine['id'], json=same, headers=headers(member_client))
    assert result.status_code == 200 and result.json()['kind'] == 'cardio'
    del same['kind']
    assert member_client.put('/api/routines/' + routine['id'], json=same, headers=headers(member_client)).json()['kind'] == 'cardio'
    routine = post_routine(member_client, cardio_body(member_client)).json()
    copy = member_client.post(f"/api/routines/{routine['id']}/duplicate", headers=headers(member_client))
    assert copy.status_code == 201, copy.text
    copy = copy.json()
    assert copy['id'] != routine['id'] and copy['name'] == 'Rodaje suave (copia)'
    assert copy['kind'] == 'cardio' and copy['archived'] is False
    assert copy['exercises'] == routine['exercises']


def test_a_cardio_session_is_not_saved_as_a_routine(member_client, engine, fake_clock):
    email, running = member_email(engine), UUID(cardio_id(member_client, 'Correr'))
    with Session(engine) as db:
        member = db.scalar(select(Member).where(Member.email == email))
        session = WorkoutSession(member_id=member.id, routine_name='Cardio', kind='cardio',
                                 started_at=fake_clock.now(), finished_at=fake_clock.now())
        db.add(session)
        db.flush()
        db.add(WorkoutCardioEntry(session_id=session.id, position=0, exercise_id=running, duration_s=1800))
        session_id = session.id
        db.commit()
    error_ = error(save_as_routine(member_client, session_id))
    assert error_['code'] == 'unsupported_kind'
    with Session(engine) as db:
        assert db.query(Routine).count() == 0
