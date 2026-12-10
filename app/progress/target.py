from datetime import timedelta

from sqlalchemy import delete, select

from app import clock
from app.errors import ApiError
from app.models import WeeklySessionTarget
from app.progress.service import local_zone

DEFAULT = 3
LOW, HIGH = 1, 14


def current_monday(member):
    today = clock.aware(clock.now()).astimezone(local_zone(member)).date()
    return today - timedelta(days=today.weekday())


def targets(db, member):
    """Stored targets of the member as [(effective_from, sessions_per_week)] ascending."""
    rows = db.execute(select(WeeklySessionTarget.effective_from, WeeklySessionTarget.sessions_per_week)
                      .where(WeeklySessionTarget.member_id == member.id)
                      .order_by(WeeklySessionTarget.effective_from)).all()
    return [(row[0], row[1]) for row in rows]


def target_for(stored, monday):
    """Target in effect for the week starting on that Monday."""
    value = DEFAULT
    for effective_from, sessions in stored:
        if effective_from <= monday:
            value = sessions
    return value


def read(db, member):
    monday = current_monday(member)
    stored = targets(db, member)
    pending = [(when, sessions) for when, sessions in stored if when > monday]
    nxt = None
    if pending:
        when, sessions = pending[-1]
        nxt = {'sessions_per_week': sessions, 'effective_from': when}
    return {'sessions_per_week': target_for(stored, monday), 'next': nxt}


def valid(raw):
    value = raw.get('sessions_per_week') if isinstance(raw, dict) else None
    return isinstance(value, int) and not isinstance(value, bool) and LOW <= value <= HIGH


def change(db, member, raw):
    if not valid(raw):
        raise ApiError(422, 'invalid_target')
    value = raw['sessions_per_week']
    monday = current_monday(member)
    db.execute(delete(WeeklySessionTarget).where(WeeklySessionTarget.member_id == member.id,
                                                  WeeklySessionTarget.effective_from > monday))
    if value != target_for(targets(db, member), monday):
        db.add(WeeklySessionTarget(member_id=member.id, effective_from=monday + timedelta(days=7),
                                   sessions_per_week=value))
    db.commit()
    return read(db, member)
