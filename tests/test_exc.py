import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.name_key import name_key
from test_migrations import catalog_database

TABLES = ('exercises', 'routines', 'routine_exercises', 'workout_sessions', 'workout_session_exercises', 'workout_session_sets')
M1, M2, ROUTINE, DONE, DRAFT = '1' * 32, '9' * 32, '3' * 32, '4' * 32, '5' * 32


def rows(conn, only=None):
    # routines.kind and workout_sessions.kind belong to 0021_cardio and are covered by tests.test_car.
    return {t: [{k: v for k, v in r.items() if t == 'exercises' or k != 'kind'} for r in conn.execute(text(f'select * from {t} order by id')).mappings()]
            for t in only or TABLES}


def seed_old(engine):
    """A routine, a finished session and a draft that reference seeded exercises, on revision 0014."""
    with engine.begin() as conn:
        ids = [r[0] for r in conn.execute(text('select id from exercises order by slug limit 2'))]
        conn.execute(text("insert into routines (id, member_id, name, notes, created_at) values (:r, :m, 'Old', 'n', '2026-01-01')"), {'r': ROUTINE, 'm': M1})
        conn.execute(text("insert into routine_exercises (id, routine_id, position, exercise_id, target_sets, target_reps, notes) values (:id, :r, 0, :e, 3, 8, 'x')"), {'id': '6' * 32, 'r': ROUTINE, 'e': ids[0]})
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at, finished_at) values (:id, :m, :r, 'Old', '2026-01-01', '2026-01-02')"), {'id': DONE, 'm': M1, 'r': ROUTINE})
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at, draft_of) values (:id, :m, :r, 'Old', '2026-01-03', :m)"), {'id': DRAFT, 'm': M1, 'r': ROUTINE})
        for n, (session, exercise) in enumerate(((DONE, ids[0]), (DRAFT, ids[1]))):
            conn.execute(text("insert into workout_session_exercises (id, session_id, position, exercise_id) values (:id, :s, 0, :e)"), {'id': f'{n + 7}' * 32, 's': session, 'e': exercise})
            conn.execute(text("insert into workout_session_sets (id, session_exercise_id, position, target_reps, weight_kg, reps, completed) values (:id, :se, 0, 8, 50, 8, 1)"), {'id': f'{n + 7}a' * 16, 'se': f'{n + 7}' * 32})


def add_member(conn, member, email):
    conn.execute(text("insert into members (id, email, password_hash, display_name, created_at) values (:id, :e, 'h', 'X', '2026-01-01')"), {'id': member, 'e': email})


def custom(conn, id_, member, name, archived=None):
    conn.execute(text("insert into exercises (id, name, name_key, member_id, archived_at) values (:id, :n, :k, :m, :a)"),
                 {'id': id_, 'n': name, 'k': name_key(name), 'm': member, 'a': archived})


def test_the_migration_keeps_existing_data_and_prepares_custom_exercises(tmp_path, monkeypatch):
    config, engine, _ = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, '0014_community_profile')
    seed_old(engine)
    with engine.connect() as conn:
        before = rows(conn)
    command.upgrade(config, 'head')
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ['0023_professional_collaboration']
    assert script.get_revision('0015_custom_exercises').down_revision == '0014_community_profile'
    with engine.connect() as conn:
        after = rows(conn)
        for table in TABLES:
            if table != 'exercises':
                assert [{k: r[k] for k in old} for r, old in zip(after[table], before[table])] == before[table], table
        assert len(after['exercises']) == 66
        for old, new in zip(before['exercises'], [r for r in after['exercises'] if r['kind'] == 'strength']):
            assert {k: new[k] for k in old} == old
            assert new['member_id'] is None and new['archived_at'] is None and new['kind'] == 'strength'
            assert new['name_key'] == name_key(old['name'])
        keys = {r['name']: r['name_key'] for r in after['exercises']}
        assert len(set(keys.values())) == 66
        assert keys['Extensión de tríceps'] == 'extension de triceps'
        assert keys['Pájaros'] == 'pajaros'
        assert keys['Jalón al pecho'] == 'jalon al pecho'
        assert keys['Press de pecho en máquina'] == 'press de pecho en maquina'
        columns = {c['name']: c for c in inspect(engine).get_columns('exercises')}
        assert all(columns[c]['nullable'] for c in ('slug', 'muscle_group', 'equipment', 'member_id', 'archived_at'))
        assert {c['name']: c for c in inspect(engine).get_columns('workout_sessions')}['routine_id']['nullable']
    with engine.begin() as conn:
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at) values (:id, :m, null, 'Entreno 11 dic', '2026-01-05')"), {'id': 'a' * 32, 'm': M1})
        add_member(conn, M2, 'two@example.com')
        custom(conn, 'b1' * 16, M1, 'Remo Pendlay')
        custom(conn, 'b2' * 16, M2, 'Remo  Pendlay')
        custom(conn, 'b3' * 16, M1, 'Press de banca')
        custom(conn, 'b4' * 16, M1, 'Press banca')
        custom(conn, 'b5' * 16, M1, 'Press banca inclinado', archived='2026-01-06')
    for member, name, archived in ((M1, 'remo PENDLAY', None), (M1, 'Press banca inclinado', None), (M2, 'Rémo Pendlay', '2026-01-06')):
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                custom(conn, 'c1' * 16, member, name, archived)
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(text("insert into exercises (id, slug, name, name_key) values (:id, 'dup', 'PRESS  BANCA', 'press banca')"), {'id': 'c2' * 16})
    with engine.connect() as conn:
        assert rows(conn, ('routines', 'routine_exercises', 'workout_session_sets'))['routines'] == before['routines']
    engine.dispose()


def test_the_migration_can_be_downgraded_and_upgraded_again(tmp_path, monkeypatch):
    config, engine, _ = catalog_database(tmp_path, monkeypatch)
    command.upgrade(config, 'head')
    with engine.begin() as conn:
        ids = [r[0] for r in conn.execute(text('select id from exercises order by slug limit 2'))]
        conn.execute(text("insert into routines (id, member_id, name, notes, created_at) values (:r, :m, 'Old', null, '2026-01-01')"), {'r': ROUTINE, 'm': M1})
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at, finished_at) values (:id, :m, :r, 'Old', '2026-01-01', '2026-01-02')"), {'id': DONE, 'm': M1, 'r': ROUTINE})
        conn.execute(text("insert into workout_session_exercises (id, session_id, position, exercise_id) values (:id, :s, 0, :e)"), {'id': '7' * 32, 's': DONE, 'e': ids[0]})
    with engine.connect() as conn:
        before = rows(conn)
    command.downgrade(config, '0014_community_profile')
    with engine.connect() as conn:
        assert {c['name'] for c in inspect(engine).get_columns('exercises')} == {'id', 'slug', 'name', 'muscle_group', 'equipment'}
        assert rows(conn)['workout_sessions'] == before['workout_sessions']
        assert [(r['id'], r['slug'], r['name']) for r in rows(conn)['exercises']] == [(r['id'], r['slug'], r['name']) for r in before['exercises'] if r['kind'] == 'strength']
        assert not {c['name']: c for c in inspect(engine).get_columns('workout_sessions')}['routine_id']['nullable']
        assert {tuple(i['column_names']) for i in inspect(engine).get_indexes('exercises') if i['unique']} == {('name',), ('slug',)}
    command.upgrade(config, 'head')
    with engine.connect() as conn:
        assert rows(conn) == before
    command.downgrade(config, '0015_custom_exercises')  # the refusal below is the one of 0015, past the cardio revision
    with engine.begin() as conn:
        add_member(conn, M2, 'two@example.com')
        custom(conn, 'b1' * 16, M2, 'Remo Pendlay')
        conn.execute(text("insert into workout_sessions (id, member_id, routine_id, routine_name, started_at) values (:id, :m, null, 'Entreno 11 dic', '2026-01-05')"), {'id': 'a' * 32, 'm': M1})
    with engine.connect() as conn:
        held = rows(conn)
    with pytest.raises(RuntimeError) as error:
        command.downgrade(config, '0014_community_profile')
    message = str(error.value)
    assert 'custom exercise' in message and 'free session' in message and '1 custom' in message and '1 free' in message
    with engine.connect() as conn:
        assert rows(conn) == held
        assert conn.execute(text('select version_num from alembic_version')).scalar_one() == '0015_custom_exercises'
    engine.dispose()


# ---- T02: custom exercises through the API ----
from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.models import Exercise
from tests.test_rtn import member_client, headers, create
from tests.test_ses import start, payload, save, finish_request, other_member, read as read_draft

EX = '/api/exercises'


def make(client, name='Remo Pendlay', **extra):
    return client.post(EX, json={'name': name, **extra}, headers=headers(client))


def archive_in_db(engine, identity):
    with Session(engine) as db:
        db.get(Exercise, UUID(identity)).archived_at = datetime(2026, 1, 2, tzinfo=timezone.utc)
        db.commit()


def picker_names(client, q=''):
    return [e['name'] for e in client.get(EX, params={'q': q}).json()]


def library_names(client, **params):
    return [e['name'] for e in client.get(EX + '/library', params=params).json()['items']]


def test_a_member_creates_a_custom_exercise(member_client, engine):
    result = make(member_client, muscle_group='back', equipment='barbell')
    assert result.status_code == 201, result.text
    body = result.json()
    assert body['slug'] is None and body['kind'] == 'strength' and body['custom'] is True
    assert body['archived'] is False and body['muscle_group'] == 'back' and body['equipment'] == 'barbell'
    assert body['name'] == 'Remo Pendlay' and body['last_performed_at'] is None
    assert 'Remo Pendlay' in picker_names(member_client)
    assert 'Remo Pendlay' in library_names(member_client)
    assert library_names(member_client, source='mine') == ['Remo Pendlay']
    # the library: archived view, ordering, last performance and bad parameters
    other = make(member_client, 'archivo zeta').json()
    archive_in_db(engine, other['id'])
    assert library_names(member_client, archived='true') == ['archivo zeta']
    assert 'archivo zeta' not in library_names(member_client)
    names = library_names(member_client)
    assert names == sorted(names, key=str.casefold) and len(names) == 67
    items = member_client.get(EX + '/library').json()['items']
    assert all(i['muscle_group'] is None and i['equipment'] is None for i in items if not i['custom'])
    assert member_client.get(EX + '/library', params={'source': 'other'}).status_code == 422
    assert member_client.get(EX + '/library', params={'archived': 'maybe'}).json() == {'error': {'code': 'invalid_request'}}
    routine = member_client.post('/api/routines', headers=headers(member_client), json={
        'name': 'R', 'exercises': [{'exercise_id': body['id'], 'target_sets': 1, 'target_reps': 5}]}).json()
    draft = start(member_client, routine)
    data = payload(draft)
    data['exercises'][0]['sets'][0] = {'weight_kg': 20, 'reps': 5, 'completed': True}
    assert save(member_client, data).status_code == 200
    finished = finish_request(member_client, read_draft(member_client)['version']).json()['session']
    mine = [i for i in member_client.get(EX + '/library', params={'source': 'mine'}).json()['items']]
    assert mine[0]['last_performed_at'] == finished['finished_at']
    assert member_client.get(f"{EX}/{body['id']}").json()['name'] == 'Remo Pendlay'
    assert member_client.get(f'{EX}/not-a-uuid').status_code == 404


def test_a_custom_exercise_needs_only_a_name(member_client):
    result = make(member_client, 'Hip thrust a una pierna')
    assert result.status_code == 201
    assert result.json()['muscle_group'] is None and result.json()['equipment'] is None


def test_an_invalid_custom_exercise_is_rejected(member_client):
    cases = [({'name': ''}, 'name', 'required'), ({'name': '   '}, 'name', 'required'),
             ({'name': 5}, 'name', 'required'), ({}, 'name', 'required'),
             ({'name': 'x' * 81}, 'name', 'too_long'),
             ({'name': 'Ok', 'muscle_group': 'wings'}, 'muscle_group', 'invalid_value'),
             ({'name': 'Ok', 'equipment': 'rope'}, 'equipment', 'invalid_value'),
             ({'name': 'Ok', 'equipment': 3}, 'equipment', 'invalid_value'),
             ({'name': 'Ok', 'kind': 'yoga'}, 'kind', 'invalid_value')]
    for data, field, code in cases:
        result = member_client.post(EX, json=data, headers=headers(member_client))
        assert result.status_code == 422, data
        assert result.json() == {'error': {'code': 'invalid_exercise', 'fields': [{'field': field, 'code': code}]}}
    assert make(member_client, 'x' * 80).status_code == 201
    assert library_names(member_client, source='mine') == ['x' * 80]


def test_a_duplicate_of_an_own_exercise_is_rejected(member_client):
    first = make(member_client).json()
    for name in (' remo  pendlay ', 'Rémo Pendlay'):
        result = make(member_client, name)
        assert result.status_code == 409
        assert result.json() == {'error': {'code': 'duplicate_name', 'existing': {
            'id': first['id'], 'name': 'Remo Pendlay', 'custom': True, 'archived': False}}}
    assert library_names(member_client, source='mine') == ['Remo Pendlay']


def test_a_duplicate_of_a_catalog_exercise_is_rejected(member_client):
    for name, expected in (('PRESS BANCA', 'Press banca'), ('Extension de triceps', 'Extensión de tríceps')):
        result = make(member_client, name)
        assert result.status_code == 409
        existing = result.json()['error']['existing']
        assert existing['name'] == expected and existing['custom'] is False and existing['archived'] is False
    assert library_names(member_client, source='mine') == []
    assert 'Extensión de tríceps' not in picker_names(member_client, 'triceps')


def test_a_near_duplicate_is_accepted(member_client):
    assert make(member_client, 'Press de banca').status_code == 201
    assert make(member_client, 'Press banca con pausa').status_code == 201


def test_two_members_can_own_the_same_name(member_client, client_factory, outbox):
    mine = make(member_client).json()
    other = other_member(client_factory, outbox)
    theirs = make(other)
    assert theirs.status_code == 201 and theirs.json()['id'] != mine['id']
    assert library_names(member_client, source='mine') == ['Remo Pendlay']
    assert [e['id'] for e in other.get(EX + '/library', params={'source': 'mine'}).json()['items']] == [theirs.json()['id']]


def test_another_member_cannot_reach_a_custom_exercise(member_client, client_factory, outbox, engine):
    mine = make(member_client).json()
    identity = mine['id']
    other = other_member(client_factory, outbox)
    assert other.get(f'{EX}/{identity}').status_code == 404
    assert other.put(f'{EX}/{identity}', json={'name': 'Hack'}, headers=headers(other)).status_code == 404
    assert other.delete(f'{EX}/{identity}', headers=headers(other)).status_code == 404
    assert other.post(f'{EX}/{identity}/restore', headers=headers(other)).status_code == 404
    assert 'Remo Pendlay' not in library_names(other) and 'Remo Pendlay' not in picker_names(other)
    assert other.get(f'{EX}/{identity}/last-time').status_code == 404
    assert other.get(f'/api/progress/exercises/{identity}').status_code == 404
    routine = {'name': 'R', 'exercises': [{'exercise_id': identity, 'target_sets': 1, 'target_reps': 5}]}
    result = other.post('/api/routines', json=routine, headers=headers(other))
    assert result.status_code == 422 and result.json() == {'error': {'code': 'unknown_exercise'}}
    own = other.post('/api/routines', headers=headers(other), json={'name': 'Own', 'exercises': [
        {'exercise_id': other.get(EX).json()[0]['id'], 'target_sets': 1, 'target_reps': 5}]}).json()
    draft = start(other, own)
    data = payload(draft)
    data['exercises'][0]['exercise_id'] = identity
    result = save(other, data)
    assert result.status_code == 422 and result.json() == {'error': {'code': 'unknown_exercise'}}
    assert member_client.get(f'{EX}/{identity}').json()['name'] == 'Remo Pendlay'
    # none of the foreign attempts changed the exercise; restoring an active one is a no-op
    assert {k: v for k, v in member_client.get(f'{EX}/{identity}').json().items() if k in mine} == mine
    assert member_client.post(f'{EX}/{identity}/restore', headers=headers(member_client)).json() == mine
    # the assistant never resolves another member's exercise, nor an archived one
    from app.ai.action_proposals import _routine
    from app.models import Member
    raw = {'name': 'Plan', 'exercises': [{'name': 'Remo Pendlay', 'sets': 3, 'reps': 8}]}
    with Session(engine) as db:
        members = {m.email: m for m in db.query(Member)}
        assert _routine(db, members['b@example.com'], raw) is None
        assert _routine(db, members['a@example.com'], raw)['payload']['exercises'][0]['exercise_id'] == identity
    archive_in_db(engine, identity)
    with Session(engine) as db:
        assert _routine(db, {m.email: m for m in db.query(Member)}['a@example.com'], raw) is None


def test_the_owner_edits_a_custom_exercise(member_client):
    created = make(member_client).json()
    path = f"{EX}/{created['id']}"
    first = member_client.put(path, json={'name': 'Remo Pendlay estricto', 'muscle_group': 'back',
                                          'equipment': 'barbell'}, headers=headers(member_client))
    assert first.status_code == 200 and first.json()['id'] == created['id']
    assert first.json()['muscle_group'] == 'back' and first.json()['equipment'] == 'barbell'
    second = member_client.put(path, json={'name': 'REMO PENDLAY ESTRICTO'}, headers=headers(member_client))
    assert second.status_code == 200 and second.json()['id'] == created['id']
    assert second.json()['name'] == 'REMO PENDLAY ESTRICTO' and second.json()['muscle_group'] is None
    third = member_client.put(path, json={'name': 'Press banca'}, headers=headers(member_client))
    assert third.status_code == 409 and third.json()['error']['code'] == 'duplicate_name'
    assert member_client.get(path).json()['name'] == 'REMO PENDLAY ESTRICTO'
    assert member_client.put(path, json={'name': 'Ok', 'kind': 'cardio'}, headers=headers(member_client)).json()[
        'error']['fields'] == [{'field': 'kind', 'code': 'invalid_value'}]
    assert member_client.put(path, json={'name': ''}, headers=headers(member_client)).status_code == 422
    # the comparison key follows the rename: the old name is free, the new one is taken
    assert make(member_client, 'Remo Pendlay').status_code == 201
    assert make(member_client, 'remo pendlay estricto').status_code == 409


def test_a_catalog_exercise_cannot_be_changed(member_client):
    press = next(e for e in member_client.get(EX).json() if e['name'] == 'Press banca')
    path = f"{EX}/{press['id']}"
    for call in (lambda: member_client.put(path, json={'name': 'Otro'}, headers=headers(member_client)),
                 lambda: member_client.delete(path, headers=headers(member_client)),
                 lambda: member_client.post(path + '/restore', headers=headers(member_client))):
        result = call()
        assert result.status_code == 409 and result.json() == {'error': {'code': 'catalog_exercise'}}
    assert member_client.get(path).json()['name'] == 'Press banca'


def test_an_archived_exercise_must_be_restored_before_editing(member_client, engine):
    created = make(member_client).json()
    archive_in_db(engine, created['id'])
    result = member_client.put(f"{EX}/{created['id']}", json={'name': 'Nuevo'}, headers=headers(member_client))
    assert result.status_code == 409 and result.json() == {'error': {'code': 'exercise_archived'}}
    assert member_client.get(f"{EX}/{created['id']}").json()['name'] == 'Remo Pendlay'


def test_a_rename_shows_everywhere_without_changing_the_figures(member_client):
    created = make(member_client).json()
    identity = created['id']
    routine = member_client.post('/api/routines', headers=headers(member_client), json={
        'name': 'Pecho y espalda', 'exercises': [{'exercise_id': identity, 'target_sets': 1, 'target_reps': 10}]}).json()
    first = routine['exercises'][0]
    assert first['slug'] is None and first['custom'] is True and first['archived'] is False
    draft = start(member_client, routine)
    data = payload(draft)
    data['exercises'][0]['sets'][0] = {'weight_kg': 50, 'reps': 10, 'completed': True}
    assert save(member_client, data).status_code == 200
    finished = finish_request(member_client, read_draft(member_client)['version']).json()['session']
    assert finished['exercises'][0]['custom'] is True and finished['exercises'][0]['slug'] is None
    routine_again = start(member_client, routine)
    assert routine_again['exercises'][0]['slug'] is None and routine_again['exercises'][0]['custom'] is True
    records_before = member_client.get('/api/progress/records').json()['exercises']
    points_before = member_client.get(f'/api/progress/exercises/{identity}').json()['points']
    renamed = member_client.put(f'{EX}/{identity}', json={'name': 'Remo Pendlay estricto'}, headers=headers(member_client))
    assert renamed.status_code == 200 and renamed.json()['id'] == identity
    name = 'Remo Pendlay estricto'
    assert member_client.get(f"/api/routines/{routine['id']}").json()['exercises'][0]['name'] == name
    detail = member_client.get(f"/api/sessions/{finished['id']}").json()['session']['exercises'][0]
    assert detail['name'] == name and detail['exercise_id'] == identity
    assert detail['slug'] is None and detail['custom'] is True and detail['archived'] is False
    assert read_draft(member_client)['exercises'][0]['name'] == name
    records = member_client.get('/api/progress/records').json()['exercises']
    assert [(r['exercise_id'], r['name'], r['weight_kg'], r['reps']) for r in records] == [
        (identity, name, 50.0, 10)]
    assert [{k: v for k, v in r.items() if k != 'name'} for r in records] == [
        {k: v for k, v in r.items() if k != 'name'} for r in records_before]
    progression = member_client.get(f'/api/progress/exercises/{identity}').json()
    assert progression['name'] == name and progression['points'] == points_before and len(points_before) == 1
    history = member_client.get('/api/sessions').json()['items']
    assert [i['routine_name'] for i in history] == ['Pecho y espalda']


def test_the_picker_offers_the_catalog_and_the_own_exercises(member_client, client_factory, outbox, engine):
    mine = make(member_client).json()
    archived = make(member_client, 'Remo archivado').json()
    archive_in_db(engine, archived['id'])
    other = other_member(client_factory, outbox)
    assert make(other, 'Remo Zancada').status_code == 201
    rows = member_client.get(EX, params={'q': 'remo'}).json()
    names = [r['name'] for r in rows]
    assert names == sorted(names, key=str.casefold)
    assert names.index('Remo con barra') < names.index('Remo Pendlay')
    assert 'Remo archivado' not in names and 'Remo Zancada' not in names
    by_name = {r['name']: r for r in rows}
    assert by_name['Remo con barra']['custom'] is False
    assert by_name['Remo Pendlay'] == {'id': mine['id'], 'slug': None, 'name': 'Remo Pendlay', 'kind': 'strength', 'custom': True}
    assert all(set(r) == {'id', 'slug', 'name', 'kind', 'custom'} for r in rows)


def routine_with(client, ids, name='Rutina propia'):
    result = client.post('/api/routines', headers=headers(client), json={'name': name, 'exercises': [
        {'exercise_id': i, 'target_sets': 2, 'target_reps': 8} for i in ids]})
    assert result.status_code == 201, result.text
    return result.json()


def delete_exercise(client, identity):
    result = client.delete(f'{EX}/{identity}', headers=headers(client))
    assert result.status_code == 200, result.text
    return result.json()


def test_an_unused_exercise_is_deleted_for_good(member_client):
    identity = make(member_client).json()['id']
    assert delete_exercise(member_client, identity) == {'outcome': 'deleted', 'exercise': None}
    assert member_client.get(f'{EX}/{identity}').status_code == 404
    assert 'Remo Pendlay' not in library_names(member_client) and 'Remo Pendlay' not in picker_names(member_client)
    assert make(member_client).status_code == 201


def test_a_used_exercise_is_archived_and_kept_where_it_is_used(member_client):
    identity = make(member_client).json()['id']
    routine = routine_with(member_client, [identity], 'Pecho y espalda')
    draft = start(member_client, routine)
    data = payload(draft)
    data['exercises'][0]['sets'][0] = {'weight_kg': 50, 'reps': 10, 'completed': True}
    assert save(member_client, data).status_code == 200
    finished = finish_request(member_client, read_draft(member_client)['version']).json()['session']
    result = delete_exercise(member_client, identity)
    assert result['outcome'] == 'archived' and result['exercise']['archived'] is True
    assert result['exercise']['id'] == identity and result['exercise']['name'] == 'Remo Pendlay'
    assert 'Remo Pendlay' not in picker_names(member_client) and 'Remo Pendlay' not in library_names(member_client)
    assert library_names(member_client, archived='true') == ['Remo Pendlay']
    kept = member_client.get(f"/api/routines/{routine['id']}").json()['exercises'][0]
    assert kept['name'] == 'Remo Pendlay' and kept['archived'] is True and kept['custom'] is True
    detail = member_client.get(f"/api/sessions/{finished['id']}").json()['session']['exercises'][0]
    assert detail['name'] == 'Remo Pendlay' and detail['archived'] is True


def test_a_deleted_routine_or_a_draft_also_makes_an_exercise_archive(member_client):
    old = make(member_client, 'Remo viejo').json()['id']
    held = make(member_client, 'Remo en borrador').json()['id']
    gone = routine_with(member_client, [old], 'Borrada')
    assert member_client.delete(f"/api/routines/{gone['id']}", headers=headers(member_client)).status_code == 204
    assert delete_exercise(member_client, old)['outcome'] == 'archived'
    draft = start(member_client, routine_with(member_client, [next(
        e['id'] for e in member_client.get(EX).json() if e['slug'] == 'bench-press')], 'Base'))
    data = payload(draft)
    data['exercises'].append({'exercise_id': held, 'notes': None, 'sets': [{'weight_kg': 0, 'reps': 0, 'completed': False}]})
    assert save(member_client, data).status_code == 200
    assert delete_exercise(member_client, held)['outcome'] == 'archived'
    assert held in [e['exercise_id'] for e in read_draft(member_client)['exercises']]


def test_an_archived_exercise_cannot_be_added_but_is_kept_where_it_is(member_client):
    identity = make(member_client).json()['id']
    held = routine_with(member_client, [identity], 'Con archivado')
    start(member_client, held)
    assert delete_exercise(member_client, identity)['outcome'] == 'archived'
    refused = {'error': {'code': 'exercise_archived', 'exercise_ids': [identity]}}
    created = member_client.post('/api/routines', headers=headers(member_client), json={'name': 'Nueva', 'exercises': [
        {'exercise_id': identity, 'target_sets': 1, 'target_reps': 5}]})
    assert created.status_code == 422 and created.json() == refused
    # the routine and the draft that already hold it save unchanged
    same = {k: held[k] for k in ('name', 'notes')} | {'exercises': [
        {k: e[k] for k in ('exercise_id', 'target_sets', 'target_reps', 'notes')} for e in held['exercises']]}
    again = member_client.put(f"/api/routines/{held['id']}", json=same, headers=headers(member_client))
    assert again.status_code == 200 and again.json()['exercises'][0]['exercise_id'] == identity
    draft = read_draft(member_client)
    assert save(member_client, payload(draft)).status_code == 200
    assert read_draft(member_client)['exercises'][0]['exercise_id'] == identity
    # adding it to another routine or to a draft that does not hold it is refused
    other = routine_with(member_client, [next(e['id'] for e in member_client.get(EX).json() if e['slug'] == 'bench-press')], 'Otra')
    added = {'name': 'Otra', 'exercises': [
        {'exercise_id': e['exercise_id'], 'target_sets': 1, 'target_reps': 5} for e in other['exercises']] + [
        {'exercise_id': identity, 'target_sets': 1, 'target_reps': 5}]}
    result = member_client.put(f"/api/routines/{other['id']}", json=added, headers=headers(member_client))
    assert result.status_code == 422 and result.json() == refused
    assert member_client.delete('/api/sessions/draft', headers=headers(member_client)).status_code == 204
    data = payload(start(member_client, other))
    data['exercises'].append({'exercise_id': identity, 'notes': None, 'sets': [{'weight_kg': 0, 'reps': 0, 'completed': False}]})
    result = save(member_client, data)
    assert result.status_code == 422 and result.json() == refused


def test_restoring_brings_the_exercise_back(member_client):
    identity = make(member_client).json()['id']
    routine_with(member_client, [identity])
    assert delete_exercise(member_client, identity)['outcome'] == 'archived'
    assert delete_exercise(member_client, identity)['outcome'] == 'archived'
    for _ in range(2):
        result = member_client.post(f'{EX}/{identity}/restore', headers=headers(member_client))
        assert result.status_code == 200 and result.json()['archived'] is False
    assert 'Remo Pendlay' in picker_names(member_client)
    edited = member_client.put(f'{EX}/{identity}', json={'name': 'Remo Pendlay estricto'}, headers=headers(member_client))
    assert edited.status_code == 200 and edited.json()['archived'] is False
    routine_with(member_client, [identity], 'Otra rutina')


def test_an_archived_name_stays_reserved(member_client):
    identity = make(member_client).json()['id']
    routine_with(member_client, [identity])
    assert delete_exercise(member_client, identity)['outcome'] == 'archived'
    result = make(member_client)
    assert result.status_code == 409 and result.json()['error']['code'] == 'duplicate_name'
    assert result.json()['error']['existing'] == {'id': identity, 'name': 'Remo Pendlay', 'custom': True, 'archived': True}


def test_a_custom_exercise_survives_deleting_its_routine(member_client):
    identity = make(member_client).json()['id']
    routine = routine_with(member_client, [identity])
    assert member_client.delete(f"/api/routines/{routine['id']}", headers=headers(member_client)).status_code == 204
    assert 'Remo Pendlay' in library_names(member_client) and 'Remo Pendlay' in picker_names(member_client)
    assert member_client.get(f'{EX}/{identity}').json()['archived'] is False


# ---- T04: library and detail with history summary ----
from decimal import Decimal

from sqlalchemy import select

from app.models import Member, Routine, RoutineExercise, WorkoutSession, WorkoutSessionExercise, WorkoutSessionSet


def member_id(engine, email='a@example.com'):
    with Session(engine) as db:
        return db.scalar(select(Member.id).where(Member.email == email))


def perform(engine, member, exercise, started, sets, deleted=False):
    """A finished session of the member with the exercise; sets are (weight, reps, completed)."""
    with Session(engine) as db:
        session = WorkoutSession(member_id=member, routine_id=None, routine_name='Entreno', started_at=started,
                                 finished_at=started.replace(hour=started.hour + 1),
                                 deleted_at=started if deleted else None)
        db.add(session)
        db.flush()
        item = WorkoutSessionExercise(session_id=session.id, position=0, exercise_id=UUID(str(exercise)))
        db.add(item)
        db.flush()
        for position, (weight, reps, completed) in enumerate(sets):
            db.add(WorkoutSessionSet(session_exercise_id=item.id, position=position, target_reps=reps,
                                     weight_kg=Decimal(str(weight)), reps=reps, completed=completed))
        db.commit()
        return str(session.id)


def day(number):
    return datetime(2026, 12, number, 10, 0, tzinfo=timezone.utc)


def test_the_library_lists_the_catalog_and_the_own_exercises(member_client, client_factory, outbox, engine):
    mine = make(member_client).json()
    archived = make(member_client, 'Press landmine').json()
    other = other_member(client_factory, outbox)
    assert make(other, 'Zancada rusa').status_code == 201
    perform(engine, member_id(engine), mine['id'], day(9), [(60, 8, True)])
    archive_in_db(engine, archived['id'])
    items = member_client.get(EX + '/library').json()['items']
    names = [i['name'] for i in items]
    assert names == sorted(names, key=str.casefold)
    assert 'Remo Pendlay' in names and 'Press banca' in names
    assert 'Press landmine' not in names and 'Zancada rusa' not in names
    by_name = {i['name']: i for i in items}
    assert by_name['Remo Pendlay']['last_performed_at'].startswith('2026-12-09T11:00:00')
    assert by_name['Remo Pendlay']['muscle_group'] is None and by_name['Remo Pendlay']['custom'] is True
    catalog = by_name['Press banca']
    assert catalog['custom'] is False and catalog['muscle_group'] is None and catalog['equipment'] is None
    assert catalog['last_performed_at'] is None
    assert library_names(member_client, source='mine') == ['Remo Pendlay']
    assert library_names(member_client, archived='true') == ['Press landmine']
    refused = member_client.get(EX + '/library', params={'source': 'other'})
    assert refused.status_code == 422 and refused.json() == {'error': {'code': 'invalid_request'}}


def test_the_detail_summarizes_the_history_of_an_exercise(member_client, engine):
    identity = make(member_client, muscle_group='back', equipment='barbell').json()['id']
    routine_with(member_client, [identity, identity], 'Espalda')
    gone = routine_with(member_client, [identity], 'Borrada')
    assert member_client.delete(f"/api/routines/{gone['id']}", headers=headers(member_client)).status_code == 204
    owner = member_id(engine)
    perform(engine, owner, identity, day(7), [(60, 8, True), (60, 6, True)])
    latest = perform(engine, owner, identity, day(9), [(62.5, 5, True), (62.5, 5, True), (65, 5, False)])
    perform(engine, owner, identity, day(10), [(70, 5, True)], deleted=True)
    detail = member_client.get(f'{EX}/{identity}').json()
    assert detail['used'] is True and detail['routines'] == 1
    assert detail['muscle_group'] == 'back' and detail['equipment'] == 'barbell'
    summary = detail['summary']
    assert (summary['sessions'], summary['sets']) == (2, 4)
    assert summary['last']['performed_at'].startswith('2026-12-09T11:00:00')
    assert summary['last']['sets'] == [{'weight_kg': 62.5, 'reps': 5}] * 2
    assert summary['best'] == {'weight_kg': 62.5, 'reps': 5, 'date': '2026-12-09', 'session_id': latest}
    assert detail['last_performed_at'].startswith('2026-12-09T11:00:00')


def test_the_detail_of_an_exercise_never_performed_shows_nothing_not_zero(member_client):
    identity = make(member_client).json()['id']
    detail = member_client.get(f'{EX}/{identity}').json()
    assert detail['used'] is False and detail['routines'] == 0
    assert detail['summary'] == {'sessions': 0, 'sets': 0, 'last': None, 'best': None}
    assert detail['last_performed_at'] is None


def test_the_detail_of_a_catalog_exercise_hides_muscle_group_and_equipment(member_client, client_factory, outbox, engine):
    bench = next(e['id'] for e in member_client.get(EX).json() if e['slug'] == 'bench-press')
    perform(engine, member_id(engine), bench, day(8), [(80, 5, True), (82.5, 3, True)])
    other = other_member(client_factory, outbox)
    perform(engine, member_id(engine, 'b@example.com'), bench, day(9), [(100, 5, True)])
    detail = member_client.get(f'{EX}/{bench}').json()
    assert detail['custom'] is False and detail['slug'] == 'bench-press'
    assert detail['muscle_group'] is None and detail['equipment'] is None
    assert detail['used'] is True and detail['routines'] == 0
    assert detail['summary']['sessions'] == 1 and detail['summary']['sets'] == 2
    assert detail['summary']['best'] == {'weight_kg': 82.5, 'reps': 3, 'date': '2026-12-08',
                                         'session_id': detail['summary']['best']['session_id']}
    assert other.get(f'{EX}/{bench}').json()['summary']['best']['weight_kg'] == 100.0


# --- cardio exercises (propose 07-manual-cardio, T02) ---

def cardio_session(engine, member_email, entries, finished=True, deleted=False, draft=False):
    """Insert a cardio session with entries (exercise id, duration_s, distance_km) straight through the models."""
    from datetime import datetime, timezone
    from decimal import Decimal
    from sqlalchemy import select
    from app.models import Member, WorkoutCardioEntry, WorkoutSession
    with Session(engine) as db:
        member = db.scalar(select(Member).where(Member.email == member_email))
        started = datetime(2026, 1, 1 + len(db.query(WorkoutSession).all()), 8, tzinfo=timezone.utc)
        session = WorkoutSession(member_id=member.id, routine_name='Cardio', kind='cardio', started_at=started,
                                 finished_at=started.replace(hour=9) if finished else None,
                                 deleted_at=started if deleted else None, draft_of=member.id if draft else None)
        db.add(session)
        db.flush()
        for position, (exercise, duration, distance) in enumerate(entries):
            db.add(WorkoutCardioEntry(session_id=session.id, position=position, exercise_id=UUID(exercise),
                                      duration_s=duration, distance_km=None if distance is None else Decimal(distance)))
        db.commit()
        return session.id


def cardio_routine(engine, member_email, exercise):
    from sqlalchemy import select
    from app.models import Member, Routine, RoutineExercise
    with Session(engine) as db:
        member = db.scalar(select(Member).where(Member.email == member_email))
        routine = Routine(member_id=member.id, name='Rodaje', kind='cardio')
        db.add(routine)
        db.flush()
        db.add(RoutineExercise(routine_id=routine.id, position=0, exercise_id=UUID(exercise), target_duration_s=1800))
        db.commit()
        return routine.id


def catalog_cardio(client, slug):
    return next(e for e in client.get(EX + '/library', params={'kind': 'cardio'}).json()['items'] if e['slug'] == slug)


def test_the_catalog_has_six_cardio_exercises(member_client):
    items = member_client.get(EX + '/library', params={'kind': 'cardio'}).json()['items']
    assert [(i['name'], i['slug']) for i in items] == [
        ('Bicicleta', 'cycling'), ('Caminar', 'walking'), ('Correr', 'running'),
        ('Elíptica', 'elliptical'), ('Natación', 'swimming'), ('Remo', 'rowing')]
    assert all(i['kind'] == 'cardio' and i['custom'] is False and i['muscle_group'] is None
               and i['equipment'] is None and i['archived'] is False for i in items)
    everything = member_client.get(EX + '/library').json()['items']
    slugs = [i['slug'] for i in everything]
    assert len(slugs) == len(set(slugs)) == 66
    strength = member_client.get(EX + '/library', params={'kind': 'strength'}).json()['items']
    assert len(strength) == 60 and 'bench-press' in {i['slug'] for i in strength}
    assert {i['slug'] for i in strength} == {i['slug'] for i in member_client.get(EX).json()}


def test_a_member_creates_a_custom_cardio_exercise(member_client, engine):
    result = make(member_client, 'Remo en el río', kind='cardio')
    assert result.status_code == 201, result.text
    body = result.json()
    assert body['slug'] is None and body['kind'] == 'cardio' and body['custom'] is True and body['archived'] is False
    assert body['muscle_group'] is None and body['equipment'] is None
    assert 'Remo en el río' in [e['name'] for e in member_client.get(EX, params={'kind': 'cardio'}).json()]
    assert 'Remo en el río' in library_names(member_client)
    assert 'Remo en el río' not in picker_names(member_client)
    # an own exercise inherited before cardio with a catalog name stays editable when its name does not change
    from app.models import Exercise, Member
    with Session(engine) as db:
        member = db.query(Member).one()
        db.add(Exercise(member_id=member.id, name='Correr', name_key=name_key('Correr'), kind='strength'))
        db.commit()
        inherited = str(db.query(Exercise).filter(Exercise.member_id == member.id, Exercise.name == 'Correr').one().id)
    kept = member_client.put(f'{EX}/{inherited}', json={'name': 'Correr', 'muscle_group': 'quads'}, headers=headers(member_client))
    assert kept.status_code == 200 and kept.json()['muscle_group'] == 'quads'
    renamed = member_client.put(f'{EX}/{inherited}', json={'name': 'Caminar'}, headers=headers(member_client))
    assert renamed.status_code == 409 and renamed.json()['error']['code'] == 'duplicate_name'


def test_a_cardio_exercise_takes_no_muscle_group_and_keeps_its_kind(member_client):
    identity = make(member_client, 'Remo en el río', kind='cardio').json()['id']
    first = make(member_client, 'Bote', kind='cardio', muscle_group='back')
    assert first.status_code == 422
    assert first.json() == {'error': {'code': 'invalid_exercise', 'fields': [{'field': 'muscle_group', 'code': 'not_applicable'}]}}
    second = member_client.put(f'{EX}/{identity}', json={'name': 'Remo en el río', 'kind': 'strength'}, headers=headers(member_client))
    assert second.status_code == 422
    assert second.json() == {'error': {'code': 'invalid_exercise', 'fields': [{'field': 'kind', 'code': 'invalid_value'}]}}
    assert library_names(member_client, source='mine') == ['Remo en el río']
    stored = member_client.get(f'{EX}/{identity}').json()
    assert stored['kind'] == 'cardio' and stored['name'] == 'Remo en el río'


def test_the_picker_offers_one_kind_at_a_time(member_client):
    make(member_client, 'Remo en el río', kind='cardio')
    make(member_client, 'Remo Pendlay')
    none = [e['name'] for e in member_client.get(EX, params={'q': 'remo'}).json()]
    assert 'Remo Pendlay' in none and 'Remo con barra' in none and 'Remo' not in none and 'Remo en el río' not in none
    cardio = member_client.get(EX, params={'q': 'remo', 'kind': 'cardio'}).json()
    assert [e['name'] for e in cardio] == ['Remo', 'Remo en el río'] and all(e['kind'] == 'cardio' for e in cardio)
    bad = member_client.get(EX, params={'q': 'remo', 'kind': 'run'})
    assert bad.status_code == 422 and bad.json()['error']['code'] == 'invalid_request'
    strength = member_client.get(EX + '/library', params={'kind': 'strength'}).json()['items']
    assert strength and all(e['kind'] == 'strength' for e in strength) and 'Remo en el río' not in [e['name'] for e in strength]
    assert member_client.get(EX + '/library', params={'kind': 'run'}).status_code == 422


def test_a_used_cardio_exercise_is_archived_and_an_unused_one_deleted(member_client, engine):
    used = make(member_client, 'Remo en el río', kind='cardio').json()['id']
    track = make(member_client, 'Pista de atletismo', kind='cardio').json()['id']
    free = make(member_client, 'Senderismo', kind='cardio').json()['id']
    session = cardio_session(engine, 'a@example.com', [(used, 1800, '5.00')])
    routine = cardio_routine(engine, 'a@example.com', track)
    first, second = delete_exercise(member_client, used), delete_exercise(member_client, track)
    assert first['outcome'] == 'archived' and first['exercise']['archived'] is True and first['exercise']['kind'] == 'cardio'
    assert second['outcome'] == 'archived' and second['exercise']['id'] == track
    assert delete_exercise(member_client, free) == {'outcome': 'deleted', 'exercise': None}
    assert member_client.get(f'{EX}/{free}').status_code == 404
    assert make(member_client, 'Senderismo', kind='cardio').status_code == 201
    from app.models import Routine, RoutineExercise, WorkoutCardioEntry
    with Session(engine) as db:
        assert str(db.query(WorkoutCardioEntry).filter_by(session_id=session).one().exercise_id) == used
        assert str(db.query(RoutineExercise).filter_by(routine_id=routine).one().exercise_id) == track
    plain = routine_with(member_client, [member_client.get(EX).json()[0]['id']], 'De fuerza')
    refused = member_client.put(f"/api/routines/{plain['id']}", headers=headers(member_client), json={'name': 'De fuerza', 'exercises': [
        {'exercise_id': used, 'target_sets': 2, 'target_reps': 8}]})
    assert refused.status_code == 422 and refused.json()['error']['code'] == 'exercise_archived'
    draft = start(member_client, plain)
    data = payload(draft)
    data['exercises'][0]['exercise_id'] = track
    saved = save(member_client, data)
    assert saved.status_code == 422 and saved.json()['error']['code'] == 'exercise_archived'
    restored = member_client.post(f'{EX}/{used}/restore', headers=headers(member_client))
    assert restored.status_code == 200 and restored.json()['archived'] is False and restored.json()['kind'] == 'cardio'


def test_the_detail_of_a_cardio_exercise_summarizes_its_sessions(member_client, engine):
    running, swimming = catalog_cardio(member_client, 'running')['id'], catalog_cardio(member_client, 'swimming')['id']
    cardio_session(engine, 'a@example.com', [(running, 1800, '5.00')])
    cardio_session(engine, 'a@example.com', [(running, 2400, None)])
    cardio_session(engine, 'a@example.com', [(running, 900, '1.00')], deleted=True)
    cardio_session(engine, 'a@example.com', [(running, 600, '2.00')], finished=False, draft=True)
    detail = member_client.get(f'{EX}/{running}').json()
    assert detail['kind'] == 'cardio' and 'best' not in detail['summary']
    summary = detail['summary']
    assert summary['sessions'] == 2 and summary['duration_s'] == 4200 and summary['distance_km'] == 5.0
    assert summary['last']['duration_s'] == 2400 and summary['last']['distance_km'] is None
    assert summary['last']['performed_at'] == detail['last_performed_at']
    nothing = member_client.get(f'{EX}/{swimming}').json()
    assert nothing['summary'] == {'sessions': 0, 'duration_s': None, 'distance_km': None, 'last': None}
    assert nothing['last_performed_at'] is None and 'best' not in nothing['summary']
