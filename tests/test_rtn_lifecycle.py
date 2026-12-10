from datetime import timedelta
from uuid import uuid4
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import Routine, WorkoutSession
from tests.test_rtn import member_client, headers, body, create, snapshot
from tests.test_ses import PATH, start, read, payload, save, other_member


def action(client, routine, verb, name=None):
    path = f"/api/routines/{routine['id'] if isinstance(routine, dict) else routine}"
    if name:
        path += f'/{name}'
    return getattr(client, verb)(path, headers=headers(client))


def names(client, archived=None):
    params = {} if archived is None else {'archived': archived}
    return [r['name'] for r in client.get('/api/routines', params=params).json()]


def test_duplicating_copies_the_routine(member_client):
    routine = create(member_client, 'Fuerza')
    result = action(member_client, routine, 'post', 'duplicate')
    assert result.status_code == 201
    copy = result.json()
    assert copy['id'] != routine['id'] and copy['name'] == 'Fuerza (copia)' and copy['archived'] is False
    assert copy['notes'] == routine['notes'] and copy['exercises'] == routine['exercises']
    data = body(member_client, 'Editada', ('plank',))
    assert member_client.put('/api/routines/' + copy['id'], json=data, headers=headers(member_client)).status_code == 200
    assert member_client.get('/api/routines/' + routine['id']).json() == routine
    long = create(member_client, 'x' * 255)
    assert len(action(member_client, long, 'post', 'duplicate').json()['name']) == 255
    assert action(member_client, routine, 'post', 'archive').status_code == 200
    again = action(member_client, routine, 'post', 'duplicate')
    assert again.status_code == 201 and again.json()['archived'] is False
    assert again.json()['name'] == 'Fuerza (copia)'


def test_archiving_hides_a_routine_and_restoring_brings_it_back(member_client, engine, fake_clock):
    routine = create(member_client, 'Fuerza')
    with Session(engine) as db:
        snapshot(db, routine['id'], fake_clock.now()).finished_at = fake_clock.now() + timedelta(days=1)
        db.commit()
    performed = member_client.get('/api/routines').json()[0]['last_performed_at']
    result = action(member_client, routine, 'post', 'archive')
    assert result.status_code == 200 and result.json()['archived'] is True
    assert names(member_client) == [] and names(member_client, True) == ['Fuerza']
    assert action(member_client, routine, 'post', 'archive').status_code == 200
    result = action(member_client, routine, 'post', 'restore')
    assert result.status_code == 200 and result.json() == routine
    assert names(member_client) == ['Fuerza'] and names(member_client, True) == []
    assert member_client.get('/api/routines').json()[0]['last_performed_at'] == performed
    assert action(member_client, routine, 'post', 'restore').status_code == 200


def test_an_archived_routine_is_read_only(member_client, engine):
    routine = create(member_client)
    action(member_client, routine, 'post', 'archive')
    result = member_client.put('/api/routines/' + routine['id'], json=body(member_client, 'Otra'), headers=headers(member_client))
    assert result.status_code == 409 and result.json() == {'error': {'code': 'routine_archived'}}
    result = member_client.post(PATH, json={'routine_id': routine['id']}, headers=headers(member_client))
    assert result.status_code == 409 and result.json() == {'error': {'code': 'routine_archived'}}
    assert member_client.get(PATH).status_code == 204
    read_back = member_client.get('/api/routines/' + routine['id'])
    assert read_back.status_code == 200 and read_back.json() == {**routine, 'archived': True}
    with Session(engine) as db:
        assert db.query(WorkoutSession).count() == 0


def test_deleting_a_routine_keeps_the_finished_sessions(member_client, engine, fake_clock):
    routine = create(member_client, 'Pierna')
    data = payload(start(member_client, routine))
    data['exercises'][0]['sets'][0] = {'weight_kg': 10, 'reps': 8, 'completed': True}
    version = save(member_client, data).json()['draft']['version']
    assert member_client.post(PATH + '/finish', json={'base_version': version}, headers=headers(member_client)).status_code == 201
    other = create(member_client, 'Otra')
    action(member_client, other, 'post', 'archive')
    assert action(member_client, other, 'delete').status_code == 204
    assert action(member_client, routine, 'delete').status_code == 204
    for verb, name in [('get', None), ('delete', None), ('post', 'duplicate'), ('post', 'archive'), ('post', 'restore')]:
        result = action(member_client, routine, verb, name)
        assert result.status_code == 404 and result.json()['error']['code'] == 'not_found', (verb, name)
    result = member_client.put('/api/routines/' + routine['id'], json=body(member_client), headers=headers(member_client))
    assert result.status_code == 404
    result = member_client.post(PATH, json={'routine_id': routine['id']}, headers=headers(member_client))
    assert result.status_code == 404
    assert names(member_client) == [] and names(member_client, True) == []
    sessions = member_client.get('/api/sessions').json()['items']
    assert [s['routine_name'] for s in sessions] == ['Pierna']
    with Session(engine) as db:
        assert [str(s.routine_id) for s in db.scalars(select(WorkoutSession))] == [routine['id']]
    assert member_client.get('/api/progress/week').json()['sessions'] == 1


def test_a_draft_outlives_its_routine(member_client):
    routine = create(member_client, 'Pierna')
    draft = start(member_client, routine)
    assert action(member_client, routine, 'post', 'archive').status_code == 200
    assert action(member_client, routine, 'delete').status_code == 204
    assert read(member_client)['id'] == draft['id']
    data = payload(draft)
    data['exercises'][0]['sets'][0] = {'weight_kg': 20, 'reps': 5, 'completed': True}
    saved = save(member_client, data)
    assert saved.status_code == 200, saved.text
    done = member_client.post(PATH + '/finish', json={'base_version': saved.json()['draft']['version']}, headers=headers(member_client))
    assert done.status_code == 201, done.text
    assert member_client.get('/api/sessions').json()['items'][0]['routine_name'] == 'Pierna'


def test_another_member_s_routine_cannot_be_changed(member_client, client_factory, outbox, engine):
    routine = create(member_client)
    other = other_member(client_factory, outbox)
    for verb, name in [('post', 'duplicate'), ('post', 'archive'), ('post', 'restore'), ('delete', None)]:
        result = action(other, routine, verb, name)
        assert result.status_code == 404 and result.json()['error']['code'] == 'not_found', (verb, name)
    assert action(other, uuid4(), 'delete').status_code == 404
    assert other.get('/api/routines').json() == []
    assert member_client.get('/api/routines/' + routine['id']).json() == routine
    with Session(engine) as db:
        row = db.scalars(select(Routine)).one()
        assert row.archived_at is None and row.deleted_at is None
