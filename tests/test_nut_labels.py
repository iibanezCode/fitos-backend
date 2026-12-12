from sqlalchemy import delete
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from app.models import NutritionMeal
from tests.test_nut_foods import create as food_create
from tests.test_rtn import member_client, headers
from tests.test_auth_session import login

URL = '/api/nutrition/meals'
DEFAULTS = ['Desayuno', 'Comida', 'Cena', 'Snacks']


def post(client, name, **extra):
    return client.post(URL, json={'name': name, **extra}, headers=headers(client))


def patch(client, label_id, **body):
    return client.patch(URL + '/' + label_id, json=body, headers=headers(client))


def names(client):
    return [label['name'] for label in client.get(URL).json()]


def test_four_meal_labels_exist_by_default(member_client):
    labels = member_client.get(URL).json()
    assert [x['name'] for x in labels] == DEFAULTS
    assert [x['position'] for x in labels] == list(range(4))


def test_a_ninth_meal_label_is_rejected(member_client):
    for i in range(4):
        assert post(member_client, f'Extra {i}').status_code == 201
    before = member_client.get(URL).json()
    result = post(member_client, 'Ninth')
    assert result.status_code == 422 and result.json()['error']['code'] == 'max_labels'
    result = post(member_client, ' ')
    assert result.status_code == 422 and result.json()['error'] == {'code': 'invalid_label', 'fields': ['name']}
    assert member_client.get(URL).json() == before


def test_labels_are_renamed_and_reordered_for_all_days(member_client, client_factory, outbox):
    before = member_client.get(URL).json()
    other = client_factory()
    other.post('/api/auth/register', json={'email': 'labels@example.com', 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email='labels@example.com').status_code == 200
    other_before = other.get(URL).json()
    food = food_create(member_client)
    for date in ('2026-01-01', '2025-12-31'):
        entry = {'date': date, 'meal_id': before[3]['id'], 'food_id': food['id'], 'quantity': 50, 'unit': 'g'}
        assert member_client.post('/api/nutrition/entries', json=entry, headers=headers(member_client)).status_code == 201
    result = patch(member_client, before[3]['id'], name='Merienda', position=2)
    assert result.status_code == 200, result.text
    after = result.json()
    assert [x['name'] for x in after] == ['Desayuno', 'Comida', 'Merienda', 'Cena']
    assert [x['id'] for x in after] == [before[i]['id'] for i in (0, 1, 3, 2)]
    assert other.get(URL).json() == other_before
    for date in ('2026-01-01', '2025-12-31'):  # the existing entries appear under Merienda on every date
        meals = member_client.get('/api/nutrition/day', params={'date': date}).json()['meals']
        assert [m['name'] for m in meals] == ['Desayuno', 'Comida', 'Merienda', 'Cena']
        assert len(meals[2]['entries']) == 1


def test_default_labels_are_created_once(member_client, engine, monkeypatch):
    first = member_client.get(URL).json()
    assert member_client.get(URL).json() == first
    with Session(engine) as db:
        db.execute(delete(NutritionMeal))
        db.commit()
    second = member_client.get(URL).json()
    assert [x['name'] for x in second] == DEFAULTS
    assert member_client.get(URL).json() == second
    assert len(second) == 4
    with Session(engine) as db:
        db.execute(delete(NutritionMeal))
        db.commit()
    original_commit = Session.commit
    calls = []
    def competing_commit(db):
        original_commit(db)
        if not calls:
            calls.append(1)
            raise IntegrityError('insert', {}, Exception('simulated competing first read'))
    monkeypatch.setattr(Session, 'commit', competing_commit)
    third = member_client.get(URL).json()
    assert [x['name'] for x in third] == DEFAULTS
    assert len(third) == 4 and len(calls) == 1


def test_label_edits_are_validated(member_client):
    labels = member_client.get(URL).json()
    identifier = labels[0]['id']
    for body, fields in [({'name': ' '}, ['name']), ({'name': 'x'*61}, ['name']), ({'name': 7}, ['name']), ({'name': None}, ['name']), ({'position': True}, ['position']), ({'position': 1.5}, ['position']), ({'position': 9}, ['position']), ({}, []), ({'unknown': 1}, [])]:
        result = patch(member_client, identifier, **body)
        assert result.status_code == 422 and result.json()['error'] == {'code': 'invalid_label', 'fields': fields}
        assert member_client.get(URL).json() == labels
    result = patch(member_client, identifier, name='Changed', position=9)
    assert result.status_code == 422 and member_client.get(URL).json() == labels
    for body in ({'name': ' '}, {'name': 'x'*61}, {'name': 3}, {'name': None}):
        result = member_client.post(URL, json=body, headers=headers(member_client))
        assert result.status_code == 422 and result.json()['error']['code'] == 'invalid_label'
    for method, endpoint in [('post', URL), ('patch', URL + '/' + identifier)]:
        for kwargs in ({'json': [1]}, {'content': '{bad', 'headers': {**headers(member_client), 'Content-Type': 'application/json'}}):
            options = dict(kwargs)
            options.setdefault('headers', headers(member_client))
            result = getattr(member_client, method)(endpoint, **options)
            assert result.status_code == 422 and result.json()['error']['code'] == 'invalid_request'
    assert member_client.get(URL).json() == labels
    assert post(member_client, '  Extra  ', unknown=1).json()['name'] == 'Extra'
    changed = patch(member_client, identifier, name='  Desayuno nuevo  ', unknown=1)
    assert changed.status_code == 200 and changed.json()[0]['name'] == 'Desayuno nuevo'


def test_label_ids_and_creation_behave(member_client, client_factory, outbox, monkeypatch):
    assert patch(member_client, 'bad', name='X').status_code == 404
    owned = member_client.get(URL).json()[0]['id']
    other = client_factory()
    other.post('/api/auth/register', json={'email': 'another-label@example.com', 'password': 'long password'})
    other.post('/api/auth/verify', json={'token': outbox.messages[-1][2]})
    assert login(other, email='another-label@example.com').status_code == 200
    assert patch(other, owned, name='X').status_code == 404
    created = post(other, '  Merienda  ')
    assert created.status_code == 201 and created.json()['name'] == 'Merienda' and created.json()['position'] == 4
    assert names(other) == DEFAULTS + ['Merienda']
    original_commit = Session.commit
    calls = []
    def colliding_commit(db):
        if not calls:
            calls.append(1)
            raise IntegrityError('insert', {}, Exception('simulated position collision'))
        return original_commit(db)
    monkeypatch.setattr(Session, 'commit', colliding_commit)
    retried = post(other, 'Recena')
    assert retried.status_code == 201 and retried.json()['position'] == 5
    assert len(calls) == 1
    def filling_commit(db):
        pending = next((row for row in db.new if isinstance(row, NutritionMeal)), None)
        if pending is None:
            return original_commit(db)
        position, member_id = pending.position, pending.member_id
        db.rollback()
        db.add(NutritionMeal(member_id=member_id, name=f'Concurrent {position}', position=position))
        original_commit(db)
        raise IntegrityError('insert', {}, Exception('simulated position collision'))
    monkeypatch.setattr(Session, 'commit', filling_commit)
    full = post(other, 'Novena')
    assert full.status_code == 422 and full.json()['error']['code'] == 'max_labels'
    assert len(other.get(URL).json()) == 8

    monkeypatch.setattr(Session, 'commit', original_commit)
    original_flush = Session.flush
    flush_calls = []
    def colliding_flush(db, *args, **kwargs):
        if not flush_calls and any(isinstance(row, NutritionMeal) and row.position < 0 for row in db.dirty):
            flush_calls.append(1)
            raise IntegrityError('update', {}, Exception('simulated reorder collision'))
        return original_flush(db, *args, **kwargs)
    monkeypatch.setattr(Session, 'flush', colliding_flush)
    moved = patch(member_client, owned, position=2)
    assert moved.status_code == 200 and len(flush_calls) == 1
    assert [row['position'] for row in moved.json()] == list(range(4))
    assert moved.json()[2]['id'] == owned

    before = member_client.get(URL).json()
    def always_colliding_flush(db, *args, **kwargs):
        if any(isinstance(row, NutritionMeal) and row.position < 0 for row in db.dirty):
            raise IntegrityError('update', {}, Exception('persistent reorder collision'))
        return original_flush(db, *args, **kwargs)
    monkeypatch.setattr(Session, 'flush', always_colliding_flush)
    conflict = patch(member_client, owned, position=0)
    assert conflict.status_code == 422 and conflict.json()['error'] == {'code': 'invalid_label', 'fields': ['position']}
    assert member_client.get(URL).json() == before


def test_reordering_keeps_positions_contiguous_and_unique(member_client, engine):
    labels = member_client.get(URL).json()
    for target in (0, 3, 1):
        response = patch(member_client, labels[3]['id'], position=target)
        assert response.status_code == 200, response.text
        current = response.json()
        assert [x['position'] for x in current] == list(range(4))
        assert len({x['id'] for x in current}) == 4
    with Session(engine) as db:
        rows = db.query(NutritionMeal).all()
        assert sorted(row.position for row in rows) == list(range(4))
