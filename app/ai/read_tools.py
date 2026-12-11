"""Allowlisted read tools executed by the server for a chat turn."""
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import clock
from app.history.service import figures, visible
from app.catalog.service import scope
from app.models import Exercise, NutritionEntry, NutritionFood, WorkoutSession
from app.nutrition.calc import today
from app.progress.service import local_zone

READ_TOOLS = ('workout_summary', 'nutrition_summary', 'find_food', 'find_exercise')
MAX_DAYS = 90


@dataclass(frozen=True)
class ToolResult:
    name: str
    ok: bool = True
    code: str | None = None
    from_date: date | None = None
    to_date: date | None = None
    facts: tuple = ()
    sources: tuple = ()
    data: dict = field(default_factory=dict)


def strict_date(value) -> date | None:
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def resolve_range(member, raw) -> tuple[date, date] | None:
    if not isinstance(raw, dict):
        return None
    start, end = strict_date(raw.get('from')), strict_date(raw.get('to'))
    if start is None or end is None or start > end or end > today(member):
        return None
    if (end - start).days + 1 > MAX_DAYS:
        return None
    return start, end


def utc_window(member, start: date, end: date) -> tuple[datetime, datetime]:
    zone = local_zone(member)
    low = datetime.combine(start, time.min, tzinfo=zone).astimezone(timezone.utc)
    high = datetime.combine(end + timedelta(days=1), time.min, tzinfo=zone).astimezone(timezone.utc)
    return low, high


def fact(label: str, value, unit: str | None = None) -> dict:
    return {'label': label, 'value': float(value), 'unit': unit}


def workout_summary(db: Session, member, start: date, end: date) -> ToolResult:
    low, high = utc_window(member, start, end)
    sessions = db.scalars(select(WorkoutSession).where(
        WorkoutSession.member_id == member.id,
        WorkoutSession.started_at >= low, WorkoutSession.started_at < high,
        *visible()).order_by(WorkoutSession.started_at.asc(), WorkoutSession.id.asc())).all()
    totals = figures(db, [row.id for row in sessions])
    sets = sum(totals.get(row.id, (0, 0.0))[0] for row in sessions)
    volume = round(sum(totals.get(row.id, (0, 0.0))[1] for row in sessions), 2)
    facts = tuple(
        [fact('Entrenamientos', len(sessions)), fact('Series', sets),
         fact('Volumen total', volume, 'kg')] if sessions else [])
    sources = tuple({'kind': 'workout', 'id': str(row.id)} for row in sessions)
    data = {'sessions': [{'id': str(row.id), 'routine_name': row.routine_name,
                          'started_at': clock.aware(row.started_at).isoformat(),
                          'sets': totals.get(row.id, (0, 0.0))[0],
                          'volume_kg': totals.get(row.id, (0, 0.0))[1]} for row in sessions],
            'count': len(sessions), 'sets': sets, 'volume_kg': volume}
    return ToolResult('workout_summary', True, None, start, end, facts, sources, data)


def _amount(value) -> Decimal:
    return Decimal(0) if value is None else Decimal(value)


def nutrition_summary(db: Session, member, start: date, end: date) -> ToolResult:
    entries = db.scalars(select(NutritionEntry).where(
        NutritionEntry.member_id == member.id,
        NutritionEntry.date >= start, NutritionEntry.date <= end).order_by(
        NutritionEntry.date.asc(), NutritionEntry.id.asc())).all()
    days: dict[date, dict[str, Decimal | None]] = {}
    for entry in entries:
        bucket = days.setdefault(entry.date, {'kcal': Decimal(0), 'protein': Decimal(0),
                                              'carbs': Decimal(0), 'fat': Decimal(0), 'fiber': None})
        for key in ('kcal', 'protein', 'carbs', 'fat'):
            bucket[key] += _amount(getattr(entry, key))
        if entry.fiber is not None:
            bucket['fiber'] = (bucket['fiber'] or Decimal(0)) + entry.fiber
    ordered = sorted(days)
    totals = {key: sum((days[day][key] or Decimal(0) for day in ordered), Decimal(0))
              for key in ('kcal', 'protein', 'carbs', 'fat')}
    totals['fiber'] = (sum((days[day]['fiber'] or Decimal(0) for day in ordered), Decimal(0))
                       if any(days[day]['fiber'] is not None for day in ordered) else None)
    average = ({key: totals[key] / len(ordered) for key in ('kcal', 'protein', 'carbs', 'fat')}
               if ordered else {})
    facts = tuple([
        fact('Calorías totales', round(float(totals['kcal']), 2), 'kcal'),
        fact('Proteína total', round(float(totals['protein']), 2), 'g'),
        fact('Proteína media diaria', round(float(average['protein']), 2), 'g'),
    ] if ordered else [])
    sources = tuple({'kind': 'nutrition_day', 'date': day.isoformat()} for day in ordered)
    data = {'days': [{'date': day.isoformat(),
                      **{key: round(float(days[day][key] or 0), 2) for key in ('kcal', 'protein', 'carbs', 'fat')}}
                     for day in ordered],
            'totals': {key: (None if value is None else round(float(value), 2))
                       for key, value in totals.items()},
            'daily_average': {key: round(float(value), 2) for key, value in average.items()},
            'days_count': len(ordered)}
    return ToolResult('nutrition_summary', True, None, start, end, facts, sources, data)


def _like(value: str) -> str:
    return value.strip().lower().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


def find_food(db: Session, member, arguments: dict) -> ToolResult:
    query = arguments.get('query') if isinstance(arguments, dict) else None
    if not isinstance(query, str) or not query.strip():
        return ToolResult('find_food', data={'matches': [], 'matched': False, 'query': ''})
    rows = db.scalars(select(NutritionFood).where(
        NutritionFood.member_id == member.id,
        func.lower(NutritionFood.name).like(f'%{_like(query)}%', escape='\\')).order_by(
        func.lower(NutritionFood.name), NutritionFood.id).limit(10)).all()
    matches = [{'id': str(row.id), 'name': row.name} for row in rows]
    return ToolResult('find_food', data={'matches': matches, 'matched': bool(matches),
                                         'query': query.strip()})


def find_exercise(db: Session, member, arguments: dict) -> ToolResult:
    query = arguments.get('query') if isinstance(arguments, dict) else None
    if not isinstance(query, str) or not query.strip():
        return ToolResult('find_exercise', data={'matches': [], 'matched': False, 'query': ''})
    rows = db.scalars(select(Exercise).where(
        scope(member), Exercise.archived_at.is_(None),
        func.lower(Exercise.name).like(f'%{_like(query)}%', escape='\\')).order_by(
        func.lower(Exercise.name), Exercise.id).limit(10)).all()
    matches = [{'id': str(row.id), 'name': row.name, 'slug': row.slug} for row in rows]
    return ToolResult('find_exercise', data={'matches': matches, 'matched': bool(matches),
                                             'query': query.strip()})


def run_tools(db: Session, member, plan: dict) -> list[ToolResult]:
    span = resolve_range(member, plan.get('range'))
    results: list[ToolResult] = []
    for item in plan.get('tools') or []:
        if not isinstance(item, dict):
            continue
        name = item.get('name')
        if name not in READ_TOOLS:
            continue
        arguments = item.get('arguments')
        if not isinstance(arguments, dict):
            arguments = {key: item[key] for key in ('query',) if key in item}
        # any member identifier proposed by the model is ignored: the session member always wins
        if name in ('workout_summary', 'nutrition_summary'):
            if span is None:
                results.append(ToolResult(name, False, 'invalid_range', data={'code': 'invalid_range'}))
            elif name == 'workout_summary':
                results.append(workout_summary(db, member, *span))
            else:
                results.append(nutrition_summary(db, member, *span))
        elif name == 'find_food':
            results.append(find_food(db, member, arguments))
        else:
            results.append(find_exercise(db, member, arguments))
    return results


def turn_range(results: list[ToolResult]) -> dict | None:
    for result in results:
        if result.ok and result.from_date is not None and result.to_date is not None:
            return {'from': result.from_date.isoformat(), 'to': result.to_date.isoformat()}
    return None


def turn_facts(results: list[ToolResult]) -> list[dict]:
    return [item for result in results if result.ok for item in result.facts]


def turn_sources(results: list[ToolResult]) -> list[dict]:
    return [item for result in results if result.ok for item in result.sources]


def context(results: list[ToolResult], span: tuple[date, date] | None) -> dict:
    names = {'foods': [], 'exercises': [], 'routines': []}
    for result in results:
        if result.name == 'find_food':
            names['foods'].extend(match['name'] for match in result.data.get('matches', []))
        elif result.name == 'find_exercise':
            names['exercises'].extend(match['name'] for match in result.data.get('matches', []))
        elif result.name == 'workout_summary':
            names['routines'].extend(row['routine_name'] for row in result.data.get('sessions', []))
    return {'range': {'from': span[0].isoformat(), 'to': span[1].isoformat()} if span else None,
            'range_invalid': any(result.code == 'invalid_range' for result in results),
            'facts': turn_facts(results),
            'sources': turn_sources(results),
            'data': [{'tool': result.name, 'ok': result.ok, 'code': result.code,
                      'result': result.data} for result in results],
            'names': {key: list(dict.fromkeys(values)) for key, values in names.items()}}
