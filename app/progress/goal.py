from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app import clock
from app.errors import ApiError
from app.models import BodyGoal, BodyMeasurement
from app.progress.measurements import _number

LOW, HIGH = Decimal('20.0'), Decimal('500.0')
TENTH, HUNDREDTH = Decimal('0.1'), Decimal('0.01')


def parse(raw):
    """Validate a goal body and return its weight, or raise 422 invalid_goal."""
    body = raw if isinstance(raw, dict) else {}
    number, code = _number(body.get('weight_kg'), LOW, HIGH, True)
    if code:
        raise ApiError(422, 'invalid_goal', fields=[{'field': 'weight_kg', 'code': code}])
    return number


def latest_measurement(db, member):
    return db.scalars(select(BodyMeasurement).where(BodyMeasurement.member_id == member.id)
                      .order_by(BodyMeasurement.date.desc()).limit(1)).first()


def read(db, member):
    return db.scalar(select(BodyGoal).where(BodyGoal.member_id == member.id))


def view(goal):
    return dict(weight_kg=float(goal.weight_kg), start_kg=float(goal.start_kg), set_on=goal.set_on)


def _change(goal, weight):
    goal.weight_kg = weight
    goal.updated_at = clock.now()


def put(db, member, raw):
    """Set the goal or change it; a change keeps start_kg and set_on."""
    weight = parse(raw)
    latest = latest_measurement(db, member)
    if latest is None:
        raise ApiError(409, 'no_measurements')
    goal = read(db, member)
    if goal is not None:
        _change(goal, weight)
        db.commit()
        return view(goal)
    goal = BodyGoal(member_id=member.id, weight_kg=weight, start_kg=latest.weight_kg, set_on=latest.date)
    db.add(goal)
    try:
        db.commit()
    except IntegrityError:
        # Another request created the goal first: apply this one as a change and keep its start.
        db.rollback()
        goal = read(db, member)
        _change(goal, weight)
        db.commit()
    return view(goal)


def remove(db, member):
    db.execute(delete(BodyGoal).where(BodyGoal.member_id == member.id))
    db.commit()


def figures(goal, current):
    """The goal of the body summary with remaining_kg, progress and reached from the current weight."""
    result = dict(view(goal), remaining_kg=None, progress=None, reached=False)
    if current is None:
        return result
    target, start = goal.weight_kg, goal.start_kg
    if target == start:
        reached = True
    elif target < start:
        reached = current <= target
    else:
        reached = current >= target
    if reached:
        return dict(result, remaining_kg=0.0, progress=1.0, reached=True)
    remaining = abs(current - target).quantize(TENTH, rounding=ROUND_HALF_UP)
    ratio = min(max((start - current) / (start - target), Decimal(0)), Decimal(1))
    return dict(result, remaining_kg=float(remaining),
                progress=float(ratio.quantize(HUNDREDTH, rounding=ROUND_HALF_UP)))
