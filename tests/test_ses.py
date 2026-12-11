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

FINISH = PATH + '/finish'


def finish_request(client, version):
    return client.post(FINISH, json={'base_version': version}, headers=headers(client))


def completed_draft(client, weight=10, reps=8):
    draft = start(client)
    data = payload(draft)
    data['exercises'][0]['sets'][0] = {'weight_kg': weight, 'reps': reps, 'completed': True}
    result = save(client, data)
    assert result.status_code == 200, result.text
    return result.json()['draft']


def test_finishing_returns_the_summary(member_client, fake_clock):
    from datetime import timedelta
    draft = completed_draft(member_client, 12.5, 8)
    fake_clock.advance(timedelta(seconds=91))
    result = finish_request(member_client, draft['version'])
    assert result.status_code == 201, result.text
    answer = result.json()
    assert answer['session']['id'] == draft['id']
    assert answer['summary'] == {'kind': 'strength', 'duration_s': 91, 'sets': 1, 'volume_kg': 100.0, 'new_records': []}
    assert datetime.fromisoformat(answer['session']['finished_at']).tzinfo is not None
    assert member_client.get(PATH).status_code == 204


def test_a_session_without_completed_sets_is_blocked(member_client):
    draft = start(member_client)
    result = finish_request(member_client, draft['version'])
    assert result.status_code == 422 and result.json() == {'error': {'code': 'no_completed_set'}}
    assert read(member_client) == draft
    emptied = save(member_client, {'base_version': 1, 'exercises': []}).json()['draft']
    result = finish_request(member_client, emptied['version'])
    assert result.status_code == 422 and result.json() == {'error': {'code': 'no_completed_set'}}
    assert read(member_client) == emptied


def test_a_completed_set_with_zero_reps_blocks_completion(member_client):
    draft = start(member_client)
    for reps in (0, None):
        data = payload(draft)
        data['exercises'][1]['sets'][0] = {'weight_kg': 10, 'reps': reps, 'completed': True}
        draft = save(member_client, data).json()['draft']
        result = finish_request(member_client, draft['version'])
        assert result.status_code == 422
        assert result.json() == {'error': {'code': 'invalid_set', 'exercise_index': 1,
                                             'set_index': 0, 'reason': 'reps'}}
        assert read(member_client) == draft


def test_a_zero_load_set_completes_and_adds_zero_volume(member_client):
    draft = start(member_client)
    data = payload(draft)
    data['exercises'][0]['sets'][0] = {'weight_kg': 0, 'reps': 10, 'completed': True}
    data['exercises'][1]['sets'][0] = {'weight_kg': 2.5, 'reps': 4, 'completed': True}
    draft = save(member_client, data).json()['draft']
    result = finish_request(member_client, draft['version'])
    assert result.status_code == 201
    assert result.json()['summary'] == {'kind': 'strength', 'duration_s': 0, 'sets': 2, 'volume_kg': 10.0, 'new_records': []}


def test_pending_sets_never_reach_history_or_progreso(member_client, engine):
    draft = completed_draft(member_client)
    result = finish_request(member_client, draft['version'])
    assert result.status_code == 201
    session = result.json()['session']
    assert len(session['exercises']) == 1 and len(session['exercises'][0]['sets']) == 1
    assert result.json()['summary']['sets'] == 1
    with Session(engine) as db:
        assert db.query(WorkoutSessionExercise).count() == 1
        assert db.query(WorkoutSessionSet).count() == 1
        assert db.query(WorkoutSessionSet).first().completed is True


def test_finishing_a_stale_draft_conflicts(member_client, client_factory):
    draft = start(member_client)
    second = client_factory()
    assert login(second).status_code == 200
    saved = save(second, payload(draft)).json()['draft']
    result = finish_request(member_client, draft['version'])
    assert result.status_code == 409
    assert result.json() == {'error': {'code': 'version_conflict', 'draft': saved}}
    assert read(member_client) == saved


def test_ltima_vez_uses_the_latest_finished_session(member_client, fake_clock):
    from datetime import timedelta
    assert member_client.get(f'/api/exercises/{uuid4()}/last-time').status_code == 404
    first = completed_draft(member_client, 5, 5)
    exercise_id = first['exercises'][0]['exercise_id']
    assert finish_request(member_client, first['version']).status_code == 201
    fake_clock.advance(timedelta(seconds=10))
    second = completed_draft(member_client, 7, 3)
    response = finish_request(member_client, second['version'])
    latest = member_client.get(f'/api/exercises/{exercise_id}/last-time')
    assert latest.status_code == 200
    assert latest.json() == {'sets': [{'weight_kg': 7.0, 'reps': 3}],
                             'performed_at': response.json()['session']['finished_at']}


def test_finish_validates_in_order_and_changes_nothing_on_failure(member_client):
    draft = start(member_client)
    data = payload(draft)
    data['exercises'][0]['sets'][0] = {'weight_kg': None, 'reps': 1, 'completed': True}
    data['exercises'][1]['sets'][0] = {'weight_kg': 2, 'reps': 0, 'completed': True}
    saved = save(member_client, data).json()['draft']
    result = finish_request(member_client, saved['version'])
    assert result.json() == {'error': {'code': 'invalid_set', 'exercise_index': 0,
                                         'set_index': 0, 'reason': 'load'}}
    assert read(member_client) == saved
    data = payload(saved)
    data['exercises'][0]['sets'][0]['reps'] = 0
    saved = save(member_client, data).json()['draft']
    result = finish_request(member_client, saved['version'])
    assert result.json()['error']['reason'] == 'reps'
    assert read(member_client) == saved


def test_finish_drops_pending_sets_and_empty_exercises_in_order(member_client, engine):
    draft = start(member_client)
    data = payload(draft)
    data['exercises'][1]['sets'][1] = {'weight_kg': 4, 'reps': 6, 'completed': True}
    data['exercises'][2]['sets'][2] = {'weight_kg': 3, 'reps': 7, 'completed': True}
    saved = save(member_client, data).json()['draft']
    result = finish_request(member_client, saved['version'])
    assert result.status_code == 201
    with Session(engine) as db:
        exercises = list(db.scalars(select(WorkoutSessionExercise).order_by(WorkoutSessionExercise.position)))
        assert [e.position for e in exercises] == [0, 1]
        for row in exercises:
            sets = list(db.scalars(select(WorkoutSessionSet).where(WorkoutSessionSet.session_exercise_id == row.id)))
            assert len(sets) == 1 and sets[0].position == 0 and sets[0].target_reps is not None


def test_finish_loses_a_race_with_a_save_or_a_discard(member_client, engine):
    from sqlalchemy import update as sql_update
    draft = completed_draft(member_client)
    original_update = service.update

    def concurrent_save(model):
        with Session(engine) as other:
            other.execute(sql_update(WorkoutSession).where(WorkoutSession.id == UUID(draft['id']))
                          .values(version=WorkoutSession.version + 1))
            other.commit()
        return original_update(model)

    with patch.object(service, 'update', side_effect=concurrent_save):
        result = finish_request(member_client, draft['version'])
    assert result.status_code == 409
    assert result.json()['error']['draft']['version'] == draft['version'] + 1
    assert read(member_client)['version'] == draft['version'] + 1
    with Session(engine) as db:
        assert db.get(WorkoutSession, UUID(draft['id'])).finished_at is None

    def concurrent_discard(model):
        with Session(engine) as other:
            row = other.get(WorkoutSession, UUID(draft['id']))
            service.delete_children(other, row)
            other.delete(row)
            other.commit()
        return original_update(model)

    with patch.object(service, 'update', side_effect=concurrent_discard):
        result = finish_request(member_client, draft['version'] + 1)
    assert result.status_code == 404
    assert member_client.get(PATH).status_code == 204


def test_finish_needs_a_session_the_csrf_header_and_a_draft(client, outbox, seeded):
    assert client.post(FINISH, json={'base_version': 1}).status_code == 401
    from tests.test_acc_profile import signed_in
    signed_in(client, outbox)
    assert client.post(FINISH, json={'base_version': 1}).status_code == 403
    assert finish_request(client, 1).status_code == 404
    draft = start(client)
    assert client.post(FINISH, json={'base_version': 0}, headers=headers(client)).status_code == 422
    assert read(client) == draft


def test_finish_does_not_touch_another_member_s_draft(member_client, client_factory, outbox):
    mine = completed_draft(member_client)
    other = other_member(client_factory, outbox)
    assert finish_request(other, mine['version']).status_code == 404
    assert read(member_client) == mine


def test_last_time_ignores_deleted_drafts_other_members_and_other_exercises(member_client, client_factory, outbox, engine):
    draft = completed_draft(member_client)
    exercise_id = draft['exercises'][0]['exercise_id']
    assert member_client.get(f'/api/exercises/{exercise_id}/last-time').status_code == 204
    other = other_member(client_factory, outbox)
    their_draft = completed_draft(other)
    assert finish_request(other, their_draft['version']).status_code == 201
    assert member_client.get(f'/api/exercises/{exercise_id}/last-time').status_code == 204
    assert finish_request(member_client, draft['version']).status_code == 201
    with Session(engine) as db:
        row = db.get(WorkoutSession, UUID(draft['id']))
        from app import clock
        row.deleted_at = clock.now()
        db.commit()
    assert member_client.get(f'/api/exercises/{exercise_id}/last-time').status_code == 204
    assert member_client.get(f'/api/exercises/{uuid4()}/last-time').status_code == 404


def test_last_time_needs_a_session(client):
    assert client.get(f'/api/exercises/{uuid4()}/last-time').status_code == 401


# ---- free sessions (04-03, SES-R05 and SES-R06) ----

from datetime import timedelta, timezone
from tests.test_trp import sessions as routine_sessions, week_monday, MADRID

EXERCISES = '/api/exercises'


def finished(*args, **kwargs):
    from tests.test_his import finished as routine_finished
    return routine_finished(*args, **kwargs)


def catalog(client):
    return {e['slug']: e['id'] for e in client.get(EXERCISES).json() if e['slug']}


def own(client, name='Remo Pendlay'):
    result = client.post(EXERCISES, json={'name': name, 'muscle_group': 'back'}, headers=headers(client))
    assert result.status_code == 201, result.text
    return result.json()['id']


def free_start(client, body=None):
    return client.post(PATH, json={} if body is None else body, headers=headers(client))


def rows(*items):
    return [{'weight_kg': w, 'reps': r, 'completed': c} for w, r, c in items]


def free_save(client, draft, entries, **extra):
    data = {'base_version': draft['version'], 'exercises': [
        {'exercise_id': identity, 'notes': None, 'sets': rows(*items)} for identity, items in entries], **extra}
    return save(client, data)


def finish_free(client, fake_clock, entries, name=None, seconds=60):
    started = free_start(client, None if name is None else {'name': name})
    assert started.status_code == 201, started.text
    saved = free_save(client, started.json()['draft'], entries)
    assert saved.status_code == 200, saved.text
    fake_clock.advance(timedelta(seconds=seconds))
    result = finish_request(client, saved.json()['draft']['version'])
    assert result.status_code == 201, result.text
    return result.json()


def pecho(client):
    ids = catalog(client)
    return [(ids['bench-press'], [(80, 5, True), (80, 5, True)]), (ids['barbell-row'], [(60, 8, True)]),
            (own(client), [(50, 10, True), (50, 10, False)])]


def test_a_member_starts_a_free_session(member_client, fake_clock):
    fake_clock.value = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
    assert login(member_client).status_code == 200
    result = free_start(member_client)
    assert result.status_code == 201, result.text
    draft = result.json()['draft']
    assert draft['routine_id'] is None and draft['free'] is True
    assert draft['routine_name'] == 'Entreno 11 dic' and draft['exercises'] == [] and draft['version'] == 1
    assert read(member_client) == draft


def test_a_free_session_takes_the_given_name(member_client):
    first = free_start(member_client, {'name': ' Pierna en casa '})
    assert first.status_code == 201 and first.json()['draft']['routine_name'] == 'Pierna en casa'
    assert member_client.delete(PATH, headers=headers(member_client)).status_code == 204
    blank = free_start(member_client, {'name': '   '})
    assert blank.status_code == 201 and blank.json()['draft']['routine_name'] == 'Entreno 1 ene'
    assert member_client.delete(PATH, headers=headers(member_client)).status_code == 204
    long = free_start(member_client, {'name': 'x' * 81})
    assert long.status_code == 422 and long.json() == {'error': {'code': 'invalid_name'}}
    assert member_client.get(PATH).status_code == 204


def test_starting_from_a_routine_and_with_a_name_is_rejected(member_client, engine):
    routine = create(member_client)
    result = free_start(member_client, {'routine_id': routine['id'], 'name': 'Pierna'})
    assert result.status_code == 422 and result.json() == {'error': {'code': 'invalid_start'}}
    assert member_client.get(PATH).status_code == 204
    with Session(engine) as db:
        assert db.query(WorkoutSession).count() == 0


def test_starting_a_free_session_with_a_draft_conflicts(member_client, client_factory, outbox, engine):
    routine_draft = start(member_client)
    result = free_start(member_client)
    assert result.status_code == 409
    assert result.json() == {'error': {'code': 'draft_exists', 'draft': routine_draft}}
    second = other_member(client_factory, outbox)
    free = free_start(second).json()['draft']
    again = free_start(second)
    assert again.status_code == 409 and again.json() == {'error': {'code': 'draft_exists', 'draft': free}}
    routine = create(second, 'Otra')
    over = second.post(PATH, json={'routine_id': routine['id']}, headers=headers(second))
    assert over.status_code == 409 and over.json() == {'error': {'code': 'draft_exists', 'draft': free}}
    with Session(engine) as db:
        assert db.query(WorkoutSession).filter(WorkoutSession.draft_of.is_not(None)).count() == 2


def test_the_name_of_a_free_draft_can_be_edited(member_client):
    draft = free_start(member_client).json()['draft']
    renamed = free_save(member_client, draft, [], name='Pecho y espalda')
    assert renamed.status_code == 200
    assert renamed.json()['draft']['routine_name'] == 'Pecho y espalda' and renamed.json()['draft']['version'] == 2
    kept = free_save(member_client, renamed.json()['draft'], [])
    assert kept.json()['draft']['routine_name'] == 'Pecho y espalda' and kept.json()['draft']['version'] == 3
    blank = free_save(member_client, kept.json()['draft'], [], name='  ')
    assert blank.status_code == 422 and blank.json() == {'error': {'code': 'invalid_name'}}
    assert read(member_client) == kept.json()['draft']
    assert member_client.delete(PATH, headers=headers(member_client)).status_code == 204
    routine_draft = start(member_client)
    fixed = free_save(member_client, routine_draft, [], name='Otro')
    assert fixed.status_code == 422 and fixed.json() == {'error': {'code': 'name_not_editable'}}


def test_a_free_draft_takes_exercises_repeated_ones_included(member_client):
    ids = catalog(member_client)
    pendlay = own(member_client)
    draft = free_start(member_client).json()['draft']
    entries = [(ids['bench-press'], [(80, 5, True)]), (ids['barbell-row'], [(60, 8, False)]),
               (ids['bench-press'], [(70, 6, True), (70, 6, False)]), (pendlay, [(50, 10, False)])]
    result = free_save(member_client, draft, entries)
    assert result.status_code == 200, result.text
    saved = result.json()['draft']
    assert [e['name'] for e in saved['exercises']] == ['Press banca', 'Remo con barra', 'Press banca', 'Remo Pendlay']
    assert [len(e['sets']) for e in saved['exercises']] == [1, 1, 2, 1]
    assert saved['exercises'][0]['sets'][0]['weight_kg'] == 80 and saved['exercises'][2]['sets'][0]['weight_kg'] == 70
    assert saved['exercises'][3]['custom'] is True and read(member_client) == saved


def test_a_free_session_finishes_with_its_summary(member_client, fake_clock, engine):
    entries = pecho(member_client)
    draft = free_start(member_client, {'name': 'Pecho y espalda'}).json()['draft']
    saved = free_save(member_client, draft, entries).json()['draft']
    fake_clock.advance(timedelta(minutes=50))
    result = finish_request(member_client, saved['version'])
    assert result.status_code == 201, result.text
    answer = result.json()
    assert answer['summary'] == {'kind': 'strength', 'duration_s': 3000, 'sets': 4, 'volume_kg': 1780.0, 'new_records': answer['summary']['new_records']}
    assert answer['session']['routine_id'] is None and answer['session']['routine_name'] == 'Pecho y espalda'
    assert [len(e['sets']) for e in answer['session']['exercises']] == [2, 1, 1]
    assert member_client.get(PATH).status_code == 204
    with Session(engine) as db:
        assert db.query(WorkoutSession).filter(WorkoutSession.draft_of.is_not(None)).count() == 0


def test_a_free_draft_without_completed_sets_cannot_finish(member_client):
    empty = free_start(member_client).json()['draft']
    result = finish_request(member_client, empty['version'])
    assert result.status_code == 422 and result.json() == {'error': {'code': 'no_completed_set'}}
    assert read(member_client) == empty
    pending = free_save(member_client, empty, [(catalog(member_client)['bench-press'], [(80, 5, False)])]).json()['draft']
    result = finish_request(member_client, pending['version'])
    assert result.status_code == 422 and result.json() == {'error': {'code': 'no_completed_set'}}
    assert read(member_client) == pending


def test_a_stale_save_of_a_free_draft_conflicts(member_client, client_factory):
    first = free_start(member_client).json()['draft']
    device_a = free_save(member_client, first, []).json()['draft']
    second = client_factory()
    assert login(second).status_code == 200
    bench = catalog(member_client)['bench-press']
    device_b = free_save(second, device_a, [(bench, [(50, 8, True)])]).json()['draft']
    assert device_b['version'] == 3
    stale = free_save(member_client, device_a, [], name='Otro nombre')
    assert stale.status_code == 409
    assert stale.json() == {'error': {'code': 'version_conflict', 'draft': device_b}}
    assert read(member_client) == device_b and device_b['routine_name'] == first['routine_name']


def test_a_free_draft_can_be_discarded(member_client):
    draft = free_start(member_client).json()['draft']
    free_save(member_client, draft, pecho(member_client))
    assert member_client.delete(PATH, headers=headers(member_client)).status_code == 204
    assert member_client.get(PATH).status_code == 204


def test_free_sessions_count_in_the_week_and_the_volume(member_client, fake_clock):
    fake_clock.value = datetime(2026, 1, 14, 12, 0, tzinfo=timezone.utc)
    finished(member_client, fake_clock, None, 100, 5)
    finish_free(member_client, fake_clock, pecho(member_client), 'Pecho y espalda')
    week = member_client.get('/api/progress/week').json()
    assert week['sessions'] == 2 and week['volume_kg'] == 2280.0
    today = member_client.get('/api/sessions/today').json()
    assert [row['routine_name'] for row in today] == ['Rutina', 'Pecho y espalda']


def test_free_sessions_count_towards_the_streak(member_client, fake_clock, engine):
    from app.models import Member
    from uuid import UUID as Uid
    fake_clock.value = datetime(2026, 1, 14, 12, 0, tzinfo=timezone.utc)
    routine_sessions(member_client, engine, 1, 1)
    free_ids = []
    with Session(engine) as db:
        member = db.query(Member).one()
        for offset in (1, 2):
            started = datetime.combine(week_monday(1) + timedelta(days=offset), datetime.min.time().replace(hour=10),
                                       tzinfo=MADRID).astimezone(timezone.utc)
            row = WorkoutSession(member_id=member.id, routine_id=None, routine_name='Entreno libre',
                                 started_at=started, finished_at=started + timedelta(minutes=30))
            db.add(row)
            db.flush()
            free_ids.append(str(row.id))
        db.commit()
    assert member_client.get('/api/progress/training').json()['streak'] == {'current_weeks': 1, 'best_weeks': 1}
    assert member_client.delete(f'/api/sessions/{free_ids[0]}', headers=headers(member_client)).status_code == 204
    assert member_client.get('/api/progress/training').json()['streak'] == {'current_weeks': 0, 'best_weeks': 0}


def test_free_sessions_take_part_in_records(member_client, fake_clock):
    ids = catalog(member_client)
    routine = create(member_client, 'Torso A')
    draft = start(member_client, routine)
    data = {'base_version': draft['version'], 'exercises': [
        {'exercise_id': ids['bench-press'], 'notes': None, 'sets': rows((80, 5, True))}]}
    assert save(member_client, data).status_code == 200
    assert finish_request(member_client, 2).status_code == 201
    fake_clock.advance(timedelta(days=1))
    result = finish_free(member_client, fake_clock, [(ids['bench-press'], [(82.5, 3, True)]),
                                                    (own(member_client), [(50, 10, True)])])
    assert result['summary']['new_records'] == [
        {'exercise_id': ids['bench-press'], 'name': 'Press banca', 'weight_kg': 82.5, 'reps': 3}]
    records = member_client.get('/api/progress/records').json()['exercises']
    bench = [r for r in records if r['exercise_id'] == ids['bench-press']]
    assert [(r['weight_kg'], r['reps']) for r in bench] == [(82.5, 3)]


def test_history_lists_a_free_session_with_its_name(member_client, fake_clock):
    finished(member_client, fake_clock, create(member_client, 'Torso A'))
    fake_clock.advance(timedelta(hours=1))
    done = finish_free(member_client, fake_clock, pecho(member_client), 'Pecho y espalda')
    items = member_client.get('/api/sessions').json()['items']
    assert [(i['routine_name'], i['free']) for i in items] == [('Pecho y espalda', True), ('Torso A', False)]
    detail = member_client.get(f"/api/sessions/{done['session']['id']}").json()['session']
    assert detail['routine_id'] is None and detail['free'] is True and detail['routine_name'] == 'Pecho y espalda'
    assert [e['name'] for e in detail['exercises']] == ['Press banca', 'Remo con barra', 'Remo Pendlay']


def test_ltima_vez_uses_free_sessions(member_client, fake_clock):
    bench = catalog(member_client)['bench-press']
    done = finish_free(member_client, fake_clock, [(bench, [(80, 5, True), (80, 5, True)])])
    result = member_client.get(f'/api/exercises/{bench}/last-time')
    assert result.status_code == 200
    assert result.json()['sets'] == [{'weight_kg': 80.0, 'reps': 5}] * 2
    assert result.json()['performed_at'] == done['session']['finished_at']


def test_deleting_a_free_session_removes_its_figures(member_client, fake_clock):
    fake_clock.value = datetime(2026, 1, 14, 12, 0, tzinfo=timezone.utc)
    ids = catalog(member_client)
    done = finish_free(member_client, fake_clock, [(ids['bench-press'], [(80, 5, True), (80, 5, True)]),
                                                  (ids['barbell-row'], [(60, 8, True)]),
                                                  (own(member_client), [(50, 10, True)])])
    assert member_client.get('/api/progress/week').json()['volume_kg'] == 1780.0
    removed = member_client.delete(f"/api/sessions/{done['session']['id']}", headers=headers(member_client))
    assert removed.status_code == 204
    assert member_client.get('/api/progress/week').json()['sessions'] == 0
    assert member_client.get('/api/progress/week').json()['volume_kg'] == 0
    assert member_client.get('/api/sessions/today').json() == []
    assert member_client.get('/api/progress/records').json()['exercises'] == []
    assert member_client.get(f"/api/exercises/{ids['bench-press']}/last-time").status_code == 204


def test_routine_lists_and_the_assistant_read_free_sessions(member_client, fake_clock, engine):
    from datetime import date
    from app.ai.read_tools import workout_summary
    from app.models import Member
    fake_clock.value = datetime(2026, 1, 14, 12, 0, tzinfo=timezone.utc)
    routine = create(member_client, 'Torso A')
    finish_free(member_client, fake_clock, pecho(member_client), 'Pecho y espalda')
    listed = member_client.get('/api/routines')
    assert listed.status_code == 200
    assert [r['id'] for r in listed.json()] == [routine['id']] and listed.json()[0]['last_performed_at'] is None
    with Session(engine) as db:
        result = workout_summary(db, db.query(Member).one(), date(2026, 1, 14), date(2026, 1, 14))
    assert result.data['count'] == 1 and result.data['sessions'][0]['routine_name'] == 'Pecho y espalda'


# --- strength and cardio never mix (propose 07-manual-cardio, T05) ---
def test_one_draft_per_member_whatever_its_kind(member_client, client_factory, outbox, engine):
    from tests.test_car import insert_draft
    from tests.test_rtn import create
    strength = start(member_client)
    result = member_client.post(PATH, json={'kind': 'cardio'}, headers=headers(member_client))
    assert result.status_code == 409 and result.json()['error']['code'] == 'draft_exists'
    assert result.json()['error']['draft']['kind'] == 'strength' and result.json()['error']['draft']['id'] == strength['id']
    other = other_member(client_factory, outbox)
    insert_draft(engine, [('running', 600, None, None)], email='b@example.com')
    routine = create(other)
    result = other.post(PATH, json={'routine_id': routine['id']}, headers=headers(other))
    assert result.status_code == 409 and result.json()['error']['code'] == 'draft_exists'
    assert result.json()['error']['draft']['kind'] == 'cardio'
    with Session(engine) as db:
        assert len(db.scalars(select(WorkoutSession).where(WorkoutSession.draft_of.is_not(None))).all()) == 2


def test_a_strength_draft_stays_strength(member_client, engine):
    from app import clock
    from app.models import Exercise, Member
    running = next(e['id'] for e in member_client.get('/api/exercises', params={'kind': 'cardio'}).json() if e['name'] == 'Correr')
    bench = next(e['id'] for e in member_client.get('/api/exercises').json() if e['name'] == 'Press banca')
    draft = member_client.post(PATH, json={}, headers=headers(member_client)).json()['draft']
    assert draft['kind'] == 'strength' and draft['entries'] == [] and draft['server_now']
    assert read(member_client) == dict(draft, server_now=read(member_client)['server_now'])
    wrong = save(member_client, {'base_version': 1, 'exercises': [{'exercise_id': running, 'sets': []}]})
    assert wrong.status_code == 422 and wrong.json()['error']['code'] == 'wrong_kind' and wrong.json()['error']['exercise_ids'] == [running]
    with Session(engine) as db:
        member = db.scalar(select(Member))
        archived = Exercise(member_id=member.id, name='Pista', name_key='pista', kind='cardio', archived_at=clock.now())
        db.add(archived)
        db.commit()
        archived_id = str(archived.id)
    found = save(member_client, {'base_version': 1, 'exercises': [{'exercise_id': archived_id, 'sets': []}]})
    assert found.status_code == 422 and found.json()['error']['code'] == 'exercise_archived'
    mismatch = save(member_client, {'base_version': 1, 'entries': []})
    assert mismatch.status_code == 422 and mismatch.json()['error']['code'] == 'draft_kind_mismatch'
    assert read(member_client)['version'] == 1
    ok = save(member_client, {'base_version': 1, 'exercises': [{'exercise_id': bench, 'notes': None, 'sets': [
        {'weight_kg': 100, 'reps': 5, 'completed': True}]}]})
    assert ok.status_code == 200
    done = member_client.post(PATH + '/finish', json={'base_version': 2}, headers=headers(member_client))
    assert done.status_code == 201, done.text
    summary = done.json()['summary']
    assert summary['kind'] == 'strength' and summary['sets'] == 1 and summary['volume_kg'] == 500.0 and summary['new_records'] == []


def test_an_invalid_start_is_rejected(member_client, engine):
    from tests.test_rtn import cardio_body, post_routine
    routine = post_routine(member_client, cardio_body(member_client)).json()
    for data in ({'routine_id': routine['id'], 'kind': 'cardio'}, {'kind': 'yoga'}):
        result = member_client.post(PATH, json=data, headers=headers(member_client))
        assert result.status_code == 422 and result.json()['error']['code'] == 'invalid_start'
    assert member_client.get(PATH).status_code == 204


def test_there_is_no_last_time_for_a_cardio_exercise(member_client, engine):
    from tests.test_his import add_cardio, email_of
    add_cardio(engine, email_of(engine), [('running', 1800, 5, None, None)], datetime(2026, 1, 9, 9, 0))
    running = next(e['id'] for e in member_client.get('/api/exercises', params={'kind': 'cardio'}).json() if e['name'] == 'Correr')
    assert member_client.get(f'/api/exercises/{running}/last-time').status_code == 404
