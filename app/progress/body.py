from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import select

from app.models import BodyMeasurement
from app.progress import goal as goals
from app.progress.measurements import WINDOW_DAYS, local_today

TENTH = Decimal('0.1')


def _round(value):
    result = value.quantize(TENTH, rounding=ROUND_HALF_UP)
    return result if result != 0 else Decimal('0.0')


def _mean(rows, first, last, minimum=3):
    values = [r.weight_kg for r in rows if first <= r.date <= last]
    return _round(sum(values) / len(values)) if len(values) >= minimum else None


def body_summary(db, member):
    today = local_today(member)
    start = today - timedelta(days=WINDOW_DAYS - 1)
    rows = db.scalars(select(BodyMeasurement).where(
        BodyMeasurement.member_id == member.id,
        BodyMeasurement.date >= start - timedelta(days=13),
        BodyMeasurement.date <= today).order_by(BodyMeasurement.date.asc())).all()
    latest_row = db.scalars(select(BodyMeasurement).where(
        BodyMeasurement.member_id == member.id).order_by(BodyMeasurement.date.desc()).limit(1)).first()
    window = [r for r in rows if r.date >= start]
    points, widths = [], set()
    for row in window:
        mean = _mean(rows, row.date - timedelta(days=6), row.date)
        width = 7
        if mean is None:
            mean, width = _mean(rows, row.date - timedelta(days=13), row.date), 14
        if mean is not None:
            points.append({'date': row.date, 'weight_kg': float(mean)})
            widths.add(width)
    recent = [r for r in rows if r.date >= today - timedelta(days=13)]
    delta = None
    if len(recent) >= 3:
        delta = float(_round(recent[-1].weight_kg - recent[0].weight_kg))
    change = None
    if len(points) >= 2:
        change = float(_round(Decimal(str(points[-1]['weight_kg'])) - Decimal(str(points[0]['weight_kg']))))
    current = None
    if points:
        current = Decimal(str(points[-1]['weight_kg']))
    elif latest_row is not None:
        current = latest_row.weight_kg
    goal = goals.read(db, member)
    return {
        'from': start, 'to': today, 'count': len(window),
        'latest': None if latest_row is None else dict(
            date=latest_row.date, weight_kg=float(latest_row.weight_kg),
            waist_cm=None if latest_row.waist_cm is None else float(latest_row.waist_cm)),
        'change_kg': change,
        'trend': points or None,
        'trend_window_days': (14 if 14 in widths else 7) if points else None,
        'waist_chart': sum(1 for r in window if r.waist_cm is not None) >= 3,
        'delta_14d_kg': delta,
        'goal': None if goal is None else goals.figures(goal, current),
    }
