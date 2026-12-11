from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4
from sqlalchemy import select
from sqlalchemy.orm import Session
from app import clock
from app.models import Exercise, Member, WorkoutCardioEntry, WorkoutSession
from tests.test_rtn import member_client, headers, create
from tests.test_ses import start, payload, save, finish_request, other_member

LIST = '/api/sessions'


def encode(text):
    from base64 import urlsafe_b64encode
    return urlsafe_b64encode(text.encode()).decode().rstrip('=')


def finished(client, fake_clock, routine=None, weight=10, reps=5, seconds=60):
    draft = start(client) if routine is None else start(client, routine)
    data = payload(draft)
    data['exercises'][0]['sets'][0] = {'weight_kg': weight, 'reps': reps, 'completed': True}
    result = save(client, data)
    assert result.status_code == 200, result.text
    draft = result.json()['draft']
    started_at = fake_clock.now()
    fake_clock.advance(timedelta(seconds=seconds))
    response = finish_request(client, draft['version'])
    assert response.status_code == 201, response.text
    session = response.json()['session']
    return dict(session=session, started_at=started_at, item={
        'id': session['id'], 'started_at': session['started_at'],
        'routine_name': session['routine_name'], 'free': False, 'kind': 'strength', 'duration_s': seconds,
        'sets': 1, 'volume_kg': float(weight * reps), 'distance_km': None, 'pace_s_per_km': None})


def test_finished_sessions_are_listed_newest_first(member_client, fake_clock):
    routine = create(member_client, 'Fuerza')
    first = finished(member_client, fake_clock, routine, 10, 5, 60)
    fake_clock.advance(timedelta(days=1))
    second = finished(member_client, fake_clock, routine, 20, 5, 90)
    fake_clock.advance(timedelta(days=1))
    third = finished(member_client, fake_clock, routine, 7.5, 4, 30)
    result = member_client.get(LIST)
    assert result.status_code == 200
    page = result.json()
    assert page['next_cursor'] is None
    assert page['items'] == [third['item'], second['item'], first['item']]
    stamps = [datetime.fromisoformat(item['started_at'].replace('Z', '+00:00')) for item in page['items']]
    assert all(stamp.tzinfo is not None for stamp in stamps)
    assert stamps == sorted(stamps, reverse=True)
    assert {item['routine_name'] for item in page['items']} == {'Fuerza'}


def test_history_pages_with_an_opaque_cursor(member_client, fake_clock, engine):
    ids = [finished(member_client, fake_clock, seconds=5)['session']['id'] for _ in range(23)]
    base = datetime(2025, 12, 1, 8, 0, tzinfo=timezone.utc)
    stamps = {}
    with Session(engine) as db:
        for index, identity in enumerate(ids):
            row = db.get(WorkoutSession, UUID(identity))
            row.started_at = base + timedelta(minutes=index // 2)
            stamps[identity] = row.started_at
        db.commit()
    expected = sorted(ids, key=lambda identity: (stamps[identity], UUID(identity)), reverse=True)
    first = member_client.get(LIST)
    assert first.status_code == 200
    page = first.json()
    assert len(page['items']) == 20 and page['next_cursor']
    second = member_client.get(LIST, params={'cursor': page['next_cursor']})
    assert second.status_code == 200
    tail = second.json()
    assert len(tail['items']) == 3 and tail['next_cursor'] is None
    listed = [item['id'] for item in page['items'] + tail['items']]
    assert listed == expected
    assert len(set(listed)) == 23


def test_history_lists_only_the_member_s_finished_sessions(member_client, client_factory, outbox,
                                                           fake_clock, engine):
    mine = finished(member_client, fake_clock)
    other = other_member(client_factory, outbox)
    theirs = finished(other, fake_clock)
    gone = finished(member_client, fake_clock)
    with Session(engine) as db:
        db.get(WorkoutSession, UUID(gone['session']['id'])).deleted_at = clock.now()
        db.commit()
    draft = start(member_client)
    page = member_client.get(LIST).json()
    assert [item['id'] for item in page['items']] == [mine['session']['id']]
    assert member_client.get(LIST + '/' + draft['id']).status_code == 404
    assert member_client.get(LIST + '/' + theirs['session']['id']).status_code == 404


def test_history_needs_a_session_and_rejects_a_bad_cursor(client, outbox):
    assert client.get(LIST).status_code == 401
    assert client.get(LIST + '/' + str(uuid4())).status_code == 401
    from tests.test_acc_profile import signed_in
    signed_in(client, outbox)
    assert client.get(LIST).json() == {'items': [], 'next_cursor': None}
    for cursor in ('not base64!!', 'Zm9v', encode('2026-01-01T00:00:00+00:00|not-a-uuid'),
                   encode('nonsense'), ''):
        result = client.get(LIST, params={'cursor': cursor})
        assert result.status_code == 422, cursor
        assert result.json() == {'error': {'code': 'invalid_request'}}, cursor
    assert client.get(LIST + '/not-a-uuid').status_code == 422


def test_the_detail_shows_exercises_and_sets(member_client, fake_clock):
    routine = create(member_client, 'Pierna')
    draft = start(member_client, routine)
    data = payload(draft)
    data['exercises'][0]['sets'][0] = {'weight_kg': 100, 'reps': 5, 'completed': True}
    data['exercises'][1]['sets'][0] = {'weight_kg': 20.5, 'reps': 4, 'completed': True}
    data['exercises'][1]['sets'][1] = {'weight_kg': 0, 'reps': 10, 'completed': True}
    data['exercises'][1]['notes'] = 'Técnica'
    draft = save(member_client, data).json()['draft']
    fake_clock.advance(timedelta(seconds=125))
    assert finish_request(member_client, draft['version']).status_code == 201
    result = member_client.get(LIST + '/' + draft['id'])
    assert result.status_code == 200
    session = result.json()['session']
    assert set(session) == {'id', 'routine_id', 'routine_name', 'free', 'started_at', 'finished_at',
                            'kind', 'duration_s', 'sets', 'volume_kg', 'distance_km', 'pace_s_per_km',
                            'exercises', 'entries'}
    assert session['kind'] == 'strength' and session['entries'] == []
    assert session['id'] == draft['id']
    assert session['routine_id'] == routine['id'] and session['routine_name'] == 'Pierna'
    assert session['duration_s'] == 125 and session['sets'] == 3 and session['volume_kg'] == 582.0
    assert datetime.fromisoformat(session['started_at'].replace('Z', '+00:00')).tzinfo is not None
    assert datetime.fromisoformat(session['finished_at'].replace('Z', '+00:00')).tzinfo is not None
    assert [(e['slug'], e['notes'], e['volume_kg'], e['sets']) for e in session['exercises']] == [
        ('bench-press', 'Nota 0', 500.0, [{'weight_kg': 100.0, 'reps': 5}]),
        ('back-squat', 'Técnica', 82.0,
         [{'weight_kg': 20.5, 'reps': 4}, {'weight_kg': 0.0, 'reps': 10}]),
    ]


def test_another_member_s_or_a_deleted_session_is_not_found(member_client, client_factory, outbox,
                                                            fake_clock, engine):
    finished(member_client, fake_clock)
    other = other_member(client_factory, outbox)
    theirs = finished(other, fake_clock)
    deleted = finished(member_client, fake_clock)
    draft = start(member_client)
    with Session(engine) as db:
        db.get(WorkoutSession, UUID(deleted['session']['id'])).deleted_at = clock.now()
        db.commit()
    bodies = []
    for identity in (theirs['session']['id'], deleted['session']['id'], draft['id'], str(uuid4())):
        result = member_client.get(LIST + '/' + identity)
        assert result.status_code == 404, identity
        bodies.append(result.json())
    assert bodies == [{'error': {'code': 'not_found'}}] * 4


def test_a_draft_is_not_a_session_and_the_draft_route_keeps_its_path(member_client):
    draft = start(member_client)
    assert member_client.get('/api/sessions/draft').json()['draft']['id'] == draft['id']
    assert member_client.get(LIST + '/' + draft['id']).status_code == 404
    assert member_client.get(LIST).json() == {'items': [], 'next_cursor': None}
    assert member_client.delete('/api/sessions/draft',
                                headers=headers(member_client)).status_code == 204
    assert member_client.get('/api/sessions/draft').status_code == 204


def test_deleting_a_session_needs_confirmation(member_client, fake_clock):
    routine = create(member_client, 'Fuerza')
    previous = finished(member_client, fake_clock, routine, 10, 5, 60)
    fake_clock.advance(timedelta(hours=1))
    target = finished(member_client, fake_clock, routine, 20, 5, 60)
    identity = target['session']['id']
    exercise_id = target['session']['exercises'][0]['exercise_id']
    # Nothing is removed until the member confirms the delete.
    assert [item['id'] for item in member_client.get(LIST).json()['items']] == [
        identity, previous['session']['id']]
    assert member_client.get(LIST + '/' + identity).status_code == 200
    latest = member_client.get(f'/api/exercises/{exercise_id}/last-time').json()
    assert latest == {'sets': [{'weight_kg': 20.0, 'reps': 5}],
                      'performed_at': target['session']['finished_at']}
    assert member_client.get('/api/routines').json()[0]['last_performed_at'] == \
        target['session']['finished_at']
    result = member_client.delete(LIST + '/' + identity, headers=headers(member_client))
    assert result.status_code == 204 and result.content == b''
    assert [item['id'] for item in member_client.get(LIST).json()['items']] == [
        previous['session']['id']]
    assert member_client.get(LIST + '/' + identity).status_code == 404
    assert member_client.get(f'/api/exercises/{exercise_id}/last-time').json() == {
        'sets': [{'weight_kg': 10.0, 'reps': 5}], 'performed_at': previous['session']['finished_at']}
    assert member_client.get('/api/routines').json()[0]['last_performed_at'] == \
        previous['session']['finished_at']


def test_delete_needs_a_session_and_the_csrf_header(client, outbox, seeded, fake_clock):
    assert client.delete(LIST + '/' + str(uuid4())).status_code == 401
    from tests.test_acc_profile import signed_in
    signed_in(client, outbox)
    session = finished(client, fake_clock)
    identity = session['session']['id']
    assert client.delete(LIST + '/' + identity).status_code == 403
    assert client.get(LIST + '/' + identity).status_code == 200
    client.headers.pop('Origin')
    assert client.delete(LIST + '/' + identity, headers=headers(client)).status_code == 403
    assert client.get(LIST + '/' + identity).status_code == 200


def test_deleting_twice_or_another_member_s_session_is_404_and_changes_nothing(
        member_client, client_factory, outbox, fake_clock, engine):
    mine = finished(member_client, fake_clock)
    other = other_member(client_factory, outbox)
    theirs = finished(other, fake_clock)
    draft = start(member_client)
    for identity in (str(uuid4()), theirs['session']['id'], draft['id']):
        assert member_client.delete(LIST + '/' + identity,
                                    headers=headers(member_client)).status_code == 404
    assert member_client.get('/api/sessions/draft').status_code == 200
    assert other.get(LIST + '/' + theirs['session']['id']).status_code == 200
    identity = mine['session']['id']
    assert member_client.delete(LIST + '/' + identity,
                                headers=headers(member_client)).status_code == 204
    with Session(engine) as db:
        stamp = db.get(WorkoutSession, UUID(identity)).deleted_at
        assert stamp is not None
    assert member_client.delete(LIST + '/' + identity,
                                headers=headers(member_client)).status_code == 404
    with Session(engine) as db:
        assert db.get(WorkoutSession, UUID(identity)).deleted_at == stamp
        assert db.get(WorkoutSession, UUID(theirs['session']['id'])).deleted_at is None
        assert db.get(WorkoutSession, UUID(draft['id'])).deleted_at is None


def add_cardio(engine, email, entries, started, name='Cardio 11 dic', draft=False):
    """Insert a cardio session by model; entries are (slug, duration_s, distance_km, avg_hr, notes)."""
    with Session(engine) as db:
        member = db.scalar(select(Member).where(Member.email == email))
        total = sum(entry[1] for entry in entries)
        session = WorkoutSession(member_id=member.id, kind='cardio', routine_name=name, started_at=started,
                                 finished_at=None if draft else started + timedelta(seconds=total),
                                 draft_of=member.id if draft else None)
        db.add(session)
        db.flush()
        for position, (slug, duration, distance, heart, notes) in enumerate(entries):
            exercise = db.scalar(select(Exercise.id).where(Exercise.slug == slug))
            db.add(WorkoutCardioEntry(session_id=session.id, position=position, exercise_id=exercise,
                                      duration_s=duration, distance_km=distance, avg_hr=heart, notes=notes))
        db.commit()
        return str(session.id)


def email_of(engine):
    with Session(engine) as db:
        return db.scalar(select(Member.email))


def test_history_lists_cardio_and_strength_sessions_together(member_client, fake_clock, engine):
    fake_clock.value = datetime(2026, 1, 9, 9, 30, tzinfo=timezone.utc)
    routine = create(member_client, 'Torso A')
    strength = finished(member_client, fake_clock, routine, 100, 12, 3600)
    cardio = add_cardio(engine, email_of(engine), [('running', 1800, 5, None, None)],
                        datetime(2026, 1, 9, 10, 0, tzinfo=timezone.utc))
    items = member_client.get(LIST).json()['items']
    assert [item['id'] for item in items] == [cardio, strength['session']['id']]
    run, lift = items
    assert (run['kind'], run['duration_s'], run['sets'], run['volume_kg'], run['distance_km'],
            run['pace_s_per_km'], run['free']) == ('cardio', 1800, None, None, 5.0, 360, True)
    assert (lift['kind'], lift['distance_km'], lift['pace_s_per_km']) == ('strength', None, None)
    assert lift['sets'] == 1 and lift['volume_kg'] == 1200.0


def test_the_detail_of_a_cardio_session_lists_its_entries(member_client, engine):
    started = datetime(2026, 1, 8, 8, 0, tzinfo=timezone.utc)
    identity = add_cardio(engine, email_of(engine), [('running', 1500, 5, 150, None), ('walking', 600, None, None, 'Cuesta')],
                          started)
    result = member_client.get(LIST + '/' + identity)
    assert result.status_code == 200
    session = result.json()['session']
    assert session['kind'] == 'cardio' and session['exercises'] == []
    assert session['sets'] is None and session['volume_kg'] is None
    assert session['duration_s'] == 2100 and session['distance_km'] == 5.0 and session['pace_s_per_km'] == 300
    first, second = session['entries']
    assert (first['slug'], first['duration_s'], first['distance_km'], first['avg_hr'], first['notes'],
            first['pace_s_per_km']) == ('running', 1500, 5.0, 150, None, 300)
    assert (second['slug'], second['duration_s'], second['distance_km'], second['avg_hr'], second['notes'],
            second['pace_s_per_km']) == ('walking', 600, None, None, 'Cuesta', None)
    assert second['custom'] is False and second['archived'] is False and second['name']


def test_a_mixed_week_counts_both_kinds_of_session(member_client, fake_clock, engine):
    fake_clock.value = datetime(2026, 1, 9, 11, 0, tzinfo=timezone.utc)
    routine = create(member_client, 'Mixta')
    finished(member_client, fake_clock, routine, 100, 10, 60)
    finished(member_client, fake_clock, routine, 80, 10, 60)
    add_cardio(engine, email_of(engine), [('cycling', 1800, 12, None, None)],
               datetime(2026, 1, 7, 17, 0, tzinfo=timezone.utc))
    body = member_client.get('/api/progress/week').json()
    assert body['sessions'] == 3 and body['volume_kg'] == 1800.0


def test_today_lists_a_cardio_session_like_any_other(member_client, fake_clock, engine):
    fake_clock.value = datetime(2026, 1, 9, 11, 0, tzinfo=timezone.utc)
    email = email_of(engine)
    lift = add_cardio(engine, email, [('rowing', 600, None, None, None)], datetime(2026, 1, 9, 7, 0, tzinfo=timezone.utc))
    run = add_cardio(engine, email, [('running', 1800, 5, None, None)], datetime(2026, 1, 9, 17, 0, tzinfo=timezone.utc))
    add_cardio(engine, email, [('running', 1800, 5, None, None)], datetime(2026, 1, 8, 17, 0, tzinfo=timezone.utc))
    routine = create(member_client, 'Fuerza')
    strength = finished(member_client, fake_clock, routine, 10, 5, 60)
    with Session(engine) as db:
        row = db.get(WorkoutSession, UUID(strength['session']['id']))
        row.started_at = datetime(2026, 1, 9, 6, 0, tzinfo=timezone.utc)
        row.finished_at = datetime(2026, 1, 9, 6, 1, tzinfo=timezone.utc)
        db.commit()
    items = member_client.get('/api/sessions/today').json()
    assert [item['id'] for item in items] == [strength['session']['id'], lift, run]
    assert [(i['kind'], i['duration_s'], i['distance_km']) for i in items] == [
        ('strength', 60, None), ('cardio', 600, None), ('cardio', 1800, 5.0)]


def test_deleting_a_cardio_session_removes_its_figures(member_client, fake_clock, engine):
    fake_clock.value = datetime(2026, 1, 9, 11, 0, tzinfo=timezone.utc)
    routine = create(member_client, 'Fuerza')
    strength = finished(member_client, fake_clock, routine, 10, 5, 60)
    cardio = add_cardio(engine, email_of(engine), [('running', 1800, 5, None, None)],
                        datetime(2026, 1, 9, 9, 0, tzinfo=timezone.utc))
    assert member_client.get('/api/progress/week').json()['sessions'] == 2
    deleted = member_client.delete(LIST + '/' + cardio, headers=headers(member_client))
    assert deleted.status_code == 204
    assert member_client.get(LIST + '/' + cardio).status_code == 404
    assert [item['id'] for item in member_client.get(LIST).json()['items']] == [strength['session']['id']]
    assert member_client.get('/api/progress/week').json()['sessions'] == 1
    assert [item['id'] for item in member_client.get('/api/sessions/today').json()] == [strength['session']['id']]
