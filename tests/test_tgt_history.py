from datetime import datetime, timezone

from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.models import Member, NutritionTarget
from tests.test_rtn import member_client
from tests.test_tgt_target import put


def at(clock, day):
    clock.value = datetime(2026, 1, day, 12, tzinfo=timezone.utc)


def test_a_new_target_ends_the_previous_one(member_client, fake_clock, engine):
    at(fake_clock, 1)
    first = put(member_client).json()['target']
    at(fake_clock, 9)
    second = put(member_client, kcal=2200).json()['target']
    history = member_client.get('/api/nutrition/targets').json()
    assert [row['id'] for row in history] == [second['id'], first['id']]
    assert history[1]['effective_to'] == '2026-01-08'
    assert history[0]['effective_to'] is None
    # A westward timezone change can leave a target dated after local today.
    with Session(engine) as db:
        db.query(Member).one().timezone = 'America/Los_Angeles'
        db.commit()
    fake_clock.value = datetime(2026, 1, 9, 1, tzinfo=timezone.utc)
    result = put(member_client, kcal=2100)
    assert result.status_code == 200
    assert result.json()['target']['effective_from'] == '2026-01-08'
    assert all(row['effective_from'] <= (row['effective_to'] or '9999-12-31')
               for row in member_client.get('/api/nutrition/targets').json())


def test_a_target_set_twice_on_the_same_day_is_replaced(member_client, engine, monkeypatch):
    first = put(member_client).json()['target']
    original_commit = Session.commit
    attempts = []
    def colliding_commit(session):
        attempts.append(1)
        if len(attempts) == 1:
            raise IntegrityError('insert nutrition_targets', {}, Exception('unique index'))
        return original_commit(session)
    monkeypatch.setattr(Session, 'commit', colliding_commit)
    second = put(member_client, kcal=2200).json()['target']
    monkeypatch.setattr(Session, 'commit', original_commit)
    assert len(attempts) == 2
    assert first['id'] == second['id'] and second['kcal'] == 2200
    with Session(engine) as db:
        assert db.query(NutritionTarget).count() == 1


def test_past_days_keep_the_target_they_had(member_client, fake_clock):
    at(fake_clock, 5)
    put(member_client)
    at(fake_clock, 9)
    put(member_client, kcal=2200)
    def target(day):
        return member_client.get('/api/nutrition/day', params={'date': f'2026-01-{day:02d}'}).json()['target']
    assert target(4) is None
    assert target(5)['kcal'] == 2400
    assert target(9)['kcal'] == 2200


def test_the_history_lists_targets_newest_first(member_client, fake_clock):
    for day in (1, 5, 9):
        at(fake_clock, day)
        assert put(member_client).status_code == 200
    rows = member_client.get('/api/nutrition/targets').json()
    assert [row['effective_from'] for row in rows] == ['2026-01-09', '2026-01-05', '2026-01-01']
    assert rows[0]['effective_to'] is None


def test_a_future_day_shows_the_target_active_today(member_client, fake_clock):
    at(fake_clock, 9)
    current = put(member_client).json()['target']
    day = member_client.get('/api/nutrition/day', params={'date': '2026-01-10'}).json()
    assert day['readonly'] is True and day['target'] == current
