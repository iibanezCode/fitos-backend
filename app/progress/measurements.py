import json

from fastapi import Request
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import clock
from app.errors import ApiError
from app.models import BodyMeasurement
from app.progress.service import local_zone

WINDOW_DAYS = 90
TENTH = Decimal('0.1')
INVALID = object()


async def raw_body(request: Request):
    """Parse the JSON body without validating it; the routes validate it themselves."""
    try:
        return json.loads(await request.body(), parse_float=Decimal)
    except ValueError:
        return INVALID


def local_today(member):
    return clock.aware(clock.now()).astimezone(local_zone(member)).date()


def _number(value, low, high, required):
    """Return (Decimal | None, code | None) for a weight or waist value."""
    if value is None:
        return None, 'required' if required else None
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        return None, 'range'
    number = Decimal(value)
    if not low <= number <= high:
        return None, 'range'
    if number != number.quantize(TENTH):
        return None, 'decimals'
    return number.quantize(TENTH), None


def parse(raw, today):
    """Validate a measurement body. Returns (values, fields) with fields the errors."""
    body = raw if isinstance(raw, dict) else {}
    fields, values = [], {}
    when = body.get('date')
    if when in (None, ''):
        fields.append({'field': 'date', 'code': 'required'})
    else:
        parsed = None
        if isinstance(when, str) and len(when) == 10:
            try:
                parsed = date.fromisoformat(when)
            except ValueError:
                parsed = None
        if parsed is None:
            fields.append({'field': 'date', 'code': 'range'})
        elif parsed > today:
            fields.append({'field': 'date', 'code': 'future_date'})
        else:
            values['date'] = parsed
    for name, low, high, required in (('weight_kg', Decimal('20.0'), Decimal('500.0'), True),
                                      ('waist_cm', Decimal('30.0'), Decimal('300.0'), False)):
        number, code = _number(body.get(name), low, high, required)
        if code:
            fields.append({'field': name, 'code': code})
        else:
            values[name] = number
    note = body.get('note')
    if note is None:
        values['note'] = None
    elif not isinstance(note, str):
        fields.append({'field': 'note', 'code': 'range'})
    else:
        note = note.strip()
        if len(note) > 200:
            fields.append({'field': 'note', 'code': 'too_long'})
        else:
            values['note'] = note or None
    return values, fields


def view(row):
    return dict(id=row.id, date=row.date, weight_kg=float(row.weight_kg),
                waist_cm=None if row.waist_cm is None else float(row.waist_cm), note=row.note)


def owned(db, member, identity):
    try:
        key = UUID(str(identity))
    except ValueError:
        raise ApiError(404, 'not_found')
    row = db.get(BodyMeasurement, key)
    if row is None or row.member_id != member.id:
        raise ApiError(404, 'not_found')
    return row


def _checked(raw, member):
    values, fields = parse(raw, local_today(member))
    if fields:
        raise ApiError(422, 'invalid_measurement', fields=fields)
    return values


def _on(db, member, day):
    return db.scalar(select(BodyMeasurement).where(
        BodyMeasurement.member_id == member.id, BodyMeasurement.date == day))


def list_recent(db, member):
    today = local_today(member)
    rows = db.scalars(select(BodyMeasurement).where(
        BodyMeasurement.member_id == member.id,
        BodyMeasurement.date >= today - timedelta(days=WINDOW_DAYS - 1),
        BodyMeasurement.date <= today).order_by(BodyMeasurement.date.desc())).all()
    return {'items': [view(row) for row in rows]}


def create(db, member, raw):
    values = _checked(raw, member)
    existing = _on(db, member, values['date'])
    if existing:
        raise ApiError(409, 'measurement_exists', id=str(existing.id))
    row = BodyMeasurement(member_id=member.id, **values)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = _on(db, member, values['date'])
        raise ApiError(409, 'measurement_exists', id=str(existing.id))
    return view(row)


def update(db, member, identity, raw):
    row = owned(db, member, identity)
    values = _checked(raw, member)
    other = _on(db, member, values['date'])
    if other and other.id != row.id:
        raise ApiError(409, 'measurement_exists', id=str(other.id))
    for key, value in values.items():
        setattr(row, key, value)
    row.updated_at = clock.now()
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        other = _on(db, member, values['date'])
        raise ApiError(409, 'measurement_exists', id=str(other.id))
    return view(row)


def delete(db, member, identity):
    db.delete(owned(db, member, identity))
    db.commit()
