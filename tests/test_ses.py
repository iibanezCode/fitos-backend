from datetime import datetime
from uuid import UUID, uuid4
from unittest.mock import patch
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import WorkoutSession, WorkoutSessionExercise, WorkoutSessionSet
from app.workouts import service
from tests.test_rtn import member_client, headers, body, create
from tests.test_auth_session import login

PATH = '/api/sessions/draft'


def start(client, routine=None):
    routine = routine or create(client)
    result = client.post(PATH, json={'routine_id': routine['id']}, headers=headers(client))
    assert result.status_code == 201, result.text
    return result.json()['draft']


def read(client):
    return client.get(PATH).json()['draft']


def payload(draft):
    return {'base_version': draft['version'], 'exercises': [
        {'exercise_id': e['exercise_id'], 'notes': e['notes'], 'sets': [
            {k: s[k] for k in ('weight_kg', 'reps', 'completed')} for s in e['sets']]}
        for e in draft['exercises']]}


def save(client, data):
    return client.put(PATH, json=data, headers=headers(client))


def other_member(client_factory, outbox):
    client = client_factory()
    assert client.post('/api/auth/register', json={'email': 'b@example.com', 'password': 'long password'}).status_code == 202
    assert client.post('/api/auth/verify', json={'token': outbox.messages[-1][2]}).status_code == 200
    assert login(client, email='b@example.com').status_code == 200
    return client


def test_starting_a_routine_creates_the_draft(member_client, fake_clock):
    routine = create(member_client)
    draft = start(member_client, routine)
    assert draft['version'] == 1
    assert draft['routine_id'] == routine['id'] and draft['routine_name'] == routine['name']
    started = datetime.fromisoformat(draft['started_at'].replace('Z', '+00:00'))
    assert started.tzinfo is not None and started == fake_clock.now()
    assert [e['exercise_id'] for e in draft['exercises']] == [e['exercise_id'] for e in routine['exercises']]
    for i, exercise in enumerate(draft['exercises']):
        assert exercise['sets'] == [{'weight_kg': None, 'reps': None, 'target_reps': 8+i, 'completed': False}] * (i+1)
    assert read(member_client) == draft


def test_starting_with_an_existing_draft_conflicts(member_client, engine):
    routine = create(member_client)
    draft = start(member_client, routine)
    result = member_client.post(PATH, json={'routine_id': routine['id']}, headers=headers(member_client))
    assert result.status_code == 409
    assert result.json() == {'error': {'code': 'draft_exists', 'draft': draft}}
    with Session(engine) as db:
        assert db.query(WorkoutSession).count() == 1


def test_reading_without_a_draft_answers_204(member_client):
    result = member_client.get(PATH)
    assert result.status_code == 204 and result.content == b''


def test_starting_needs_an_owned_routine(member_client, client_factory, outbox, engine):
    routine = create(member_client)
    other = other_member(client_factory, outbox)
    for identity in (routine['id'], str(uuid4())):
        result = other.post(PATH, json={'routine_id': identity}, headers=headers(other))
        assert result.status_code == 404 and result.json()['error']['code'] == 'not_found'
    with Session(engine) as db:
        assert db.query(WorkoutSession).count() == 0


def test_a_racing_start_answers_draft_exists(member_client, engine):
    routine = create(member_client)
    draft = start(member_client, routine)
    real = service.current_draft
    with patch.object(service, 'current_draft', side_effect=[None]) as lookup:
        # Miss only the preflight; after the unique violation use the real winner lookup.
        def miss_once(db, member):
            lookup.side_effect = real
            return None
        lookup.side_effect = miss_once
        result = member_client.post(PATH, json={'routine_id': routine['id']}, headers=headers(member_client))
    assert result.status_code == 409
    assert result.json() == {'error': {'code': 'draft_exists', 'draft': draft}}
    with Session(engine) as db:
        assert db.query(WorkoutSession).count() == 1
        assert db.query(WorkoutSessionExercise).count() == 3
        assert db.query(WorkoutSessionSet).count() == 6


def test_each_member_has_their_own_draft(member_client, client_factory, outbox):
    mine = start(member_client)
    other = other_member(client_factory, outbox)
    assert other.get(PATH).status_code == 204
    theirs = start(other)
    assert theirs['id'] != mine['id']
    assert read(other) == theirs and read(member_client) == mine
    assert other.delete(PATH, headers=headers(other)).status_code == 204
    assert other.get(PATH).status_code == 204 and read(member_client) == mine


def test_draft_routes_need_a_session_and_the_csrf_header(client, outbox, seeded):
    for method in ('get', 'post', 'delete'):
        assert getattr(client, method)(PATH).status_code == 401
    from tests.test_acc_profile import signed_in
    signed_in(client, outbox)
    routine = create(client)
    assert client.post(PATH, json={'routine_id': routine['id']}).status_code == 403
    draft = start(client, routine)
    assert client.delete(PATH).status_code == 403
    assert read(client) == draft


def test_the_member_discards_the_draft(member_client, engine):
    start(member_client)
    assert member_client.delete(PATH, headers=headers(member_client)).status_code == 204
    assert member_client.get(PATH).status_code == 204
    assert member_client.delete(PATH, headers=headers(member_client)).status_code == 204
    with Session(engine) as db:
        for model in (WorkoutSession, WorkoutSessionExercise, WorkoutSessionSet):
            assert db.query(model).count() == 0


def test_a_draft_saved_on_one_device_resumes_on_another(member_client, client_factory):
    draft = start(member_client)
    data = payload(draft)
    data['exercises'][0]['sets'][0] = {'weight_kg': 42.125, 'reps': 7, 'completed': True}
    result = save(member_client, data)
    assert result.status_code == 200
    second = client_factory()
    assert login(second).status_code == 200
    saved = result.json()['draft']
    assert saved['version'] == 2 and saved['exercises'][0]['sets'][0]['weight_kg'] == 42.13
    assert read(second) == saved


def test_each_accepted_save_raises_the_version(member_client):
    draft = start(member_client)
    for version in (2, 3):
        result = save(member_client, payload(draft))
        assert result.status_code == 200
        draft = result.json()['draft']
        assert draft['version'] == version
        assert read(member_client) == draft


def test_a_stale_save_keeps_the_saved_version(member_client, client_factory):
    draft = start(member_client)
    second = client_factory()
    assert login(second).status_code == 200
    data = payload(draft)
    data['exercises'][0]['sets'][0] = {'weight_kg': 50, 'reps': 8, 'completed': True}
    saved = save(second, data).json()['draft']
    stale = payload(draft)
    stale['exercises'] = []
    result = save(member_client, stale)
    assert result.status_code == 409
    assert result.json() == {'error': {'code': 'version_conflict', 'draft': saved}}
    assert read(member_client) == saved


def test_a_save_keeps_target_reps_and_started_at(member_client):
    draft = start(member_client)
    data = payload(draft)
    data['started_at'] = '2000-01-01T00:00:00Z'
    data['exercises'][0]['sets'].append({'weight_kg': None, 'reps': 0, 'completed': True})
    result = save(member_client, data)
    assert result.status_code == 200
    saved = result.json()['draft']
    assert saved['started_at'] == draft['started_at']
    assert saved['routine_id'] == draft['routine_id'] and saved['routine_name'] == draft['routine_name']
    assert [s['target_reps'] for s in saved['exercises'][0]['sets']] == [8, None]
    assert [s['target_reps'] for s in saved['exercises'][1]['sets']] == [9, 9]


def test_a_save_replaces_exercises_and_sets_in_order(member_client, engine):
    draft = start(member_client)
    data = payload(draft)
    new_id = next(e['id'] for e in member_client.get('/api/exercises').json() if e['slug'] == 'deadlift')
    data['exercises'] = [data['exercises'][2], data['exercises'][0],
                         {'exercise_id': new_id, 'notes': 'Nueva', 'sets': [{'weight_kg': 0, 'reps': 0, 'completed': True}]}]
    data['exercises'][1]['sets'] = []
    result = save(member_client, data)
    assert result.status_code == 200
    saved = result.json()['draft']
    assert [e['exercise_id'] for e in saved['exercises']] == [e['exercise_id'] for e in data['exercises']]
    assert [len(e['sets']) for e in saved['exercises']] == [3, 0, 1]
    assert saved['exercises'][2]['sets'][0]['target_reps'] is None
    assert read(member_client) == saved
    with Session(engine) as db:
        rows = list(db.scalars(select(WorkoutSessionExercise).where(WorkoutSessionExercise.session_id == UUID(draft['id'])).order_by(WorkoutSessionExercise.position)))
        assert [r.position for r in rows] == [0, 1, 2]
        for row in rows:
            sets = list(db.scalars(select(WorkoutSessionSet).where(WorkoutSessionSet.session_exercise_id == row.id).order_by(WorkoutSessionSet.position)))
            assert [s.position for s in sets] == list(range(len(sets)))
    empty = save(member_client, {'base_version': 2, 'exercises': []})
    assert empty.status_code == 200 and empty.json()['draft']['exercises'] == []


def test_a_save_rejects_invalid_bodies_and_changes_nothing(member_client):
    assert save(member_client, {'base_version': 1, 'exercises': []}).status_code == 404
    draft = start(member_client)
    invalid = []
    data = payload(draft); data['exercises'][0]['exercise_id'] = str(uuid4()); invalid.append((data, 422, 'unknown_exercise'))
    for field, value in [('weight_kg', -1), ('weight_kg', 100000), ('reps', -1), ('reps', 1001), ('reps', True), ('completed', 1)]:
        data = payload(draft); data['exercises'][0]['sets'][0][field] = value; invalid.append((data, 422, 'invalid_request'))
    for value in (0, True, 1.5):
        data = payload(draft); data['base_version'] = value; invalid.append((data, 422, 'invalid_request'))
    data = payload(draft); del data['base_version']; invalid.append((data, 422, 'invalid_request'))
    data = payload(draft); data['base_version'] = 99; invalid.append((data, 409, 'version_conflict'))
    for data, status, code in invalid:
        result = save(member_client, data)
        assert result.status_code == status and result.json()['error']['code'] == code
        if status == 409:
            assert result.json()['error']['draft'] == draft
        assert read(member_client) == draft


def test_the_save_route_needs_a_session_and_the_csrf_header(client, outbox, seeded):
    assert client.put(PATH, json={'base_version': 1, 'exercises': []}).status_code == 401
    from tests.test_acc_profile import signed_in
    signed_in(client, outbox)
    draft = start(client)
    assert client.put(PATH, json=payload(draft)).status_code == 403
    assert read(client) == draft


def test_another_member_cannot_save_onto_my_draft(member_client, client_factory, outbox):
    mine = start(member_client)
    other = other_member(client_factory, outbox)
    assert save(other, payload(mine)).status_code == 404
    theirs = start(other)
    data = payload(theirs); data['exercises'] = []
    result = save(other, data)
    assert result.status_code == 200 and result.json()['draft']['version'] == 2
    assert read(member_client) == mine
