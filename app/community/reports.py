import json
import math
from datetime import timedelta

from sqlalchemy import delete, func, select

from app import clock
from app.config import settings
from app.community import friends, profiles, service
from app.errors import ApiError
from app.models import CommunityReport

REASONS = ('harassment', 'impersonation', 'inappropriate_content', 'spam', 'other')
NOTE_MAX = 500
DAILY_LIMIT, DAILY_WINDOW = 5, timedelta(hours=24)
RETENTION_MONTHS = 12


def months_ago(moment, months):
    """The same wall-clock instant `months` calendar months earlier (a missing day clamps to the month end)."""
    total = moment.year * 12 + moment.month - 1 - months
    year, month = divmod(total, 12)
    day = moment.day
    while True:
        try:
            return moment.replace(year=year, month=month + 1, day=day)
        except ValueError:
            day -= 1


def sweep(db):
    """Delete reports (with their snapshot) older than 12 months; the caller commits."""
    cutoff = months_ago(clock.now(), RETENTION_MONTHS)
    db.execute(delete(CommunityReport).where(CommunityReport.created_at <= cutoff))


def validate(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get('handle'), str):
        raise ApiError(422, 'invalid_request')
    note = raw.get('note')
    if note is not None and not isinstance(note, str):
        raise ApiError(422, 'invalid_request')
    fields = []
    reason = raw.get('reason')
    if not isinstance(reason, str) or reason not in REASONS:
        fields.append({'field': 'reason', 'code': 'invalid_value'})
    note = (note or '').strip() or None
    if note is not None and len(note) > NOTE_MAX:
        fields.append({'field': 'note', 'code': 'too_long'})
    if fields:
        raise ApiError(422, 'invalid_report', fields=fields)
    return raw['handle'].lower(), reason, note


def create(db, member, raw, mailer=None):
    handle, reason, note = validate(raw)
    sweep(db)
    db.commit()
    target = friends.member_by_handle(db, handle)
    if target is None:
        raise ApiError(404, 'not_found')
    if target == member.id:
        raise ApiError(422, 'self_report')
    existing = db.scalar(select(CommunityReport.id).where(
        CommunityReport.reporter_id == member.id, CommunityReport.reported_id == target,
        CommunityReport.state == 'open'))
    if existing is not None:
        raise ApiError(409, 'report_open', id=str(existing))
    now = clock.now()
    recent = list(db.scalars(select(CommunityReport.created_at).where(
        CommunityReport.reporter_id == member.id, CommunityReport.created_at > now - DAILY_WINDOW
    ).order_by(CommunityReport.created_at.desc()).limit(DAILY_LIMIT)))
    if len(recent) >= DAILY_LIMIT:
        wait = max(1, math.ceil((clock.aware(recent[-1]) + DAILY_WINDOW - now).total_seconds()))
        raise ApiError(429, 'rate_limited', scope='daily', retry_after_s=wait)
    owner = profiles.by_handle(db, handle)
    rel = profiles.relation(db, member.id, target)
    snapshot = profiles.seen_by(db, owner, rel, member.id)
    row = CommunityReport(reporter_id=member.id, reported_id=target, reported_handle=owner.handle, reason=reason,
                          note=note, snapshot=snapshot, state='open', created_at=now, operator_emailed=False)
    db.add(row)
    mine = service.ensure(db, member)
    service.audit(db, 'report_created', mine.pseudonym, owner.pseudonym)
    db.commit()
    if mailer is not None:
        notify_operator(db, mailer, row, mine.handle)
    return {'id': str(row.id)}


def body_of(row, reporter_handle):
    return '\n'.join([
        f'Reporte: {row.id}', f'Motivo: {row.reason}', f'Nota: {row.note or "-"}',
        f'Reportante: {reporter_handle or "(sin handle)"}', f'Reportado: {row.reported_handle}',
        f'Fecha: {clock.aware(row.created_at).isoformat()}',
        f'Instantanea: {json.dumps(row.snapshot, ensure_ascii=False, sort_keys=True)}'])


def notify_operator(db, mailer, row, reporter_handle):
    """Email the operator after the report is stored; a failed send is recorded and never raised."""
    try:
        mailer.send_report(settings.operator_email, f'[FitOS] Nuevo reporte {row.id}', body_of(row, reporter_handle))
    except Exception:
        return
    row.operator_emailed = True
    db.commit()
