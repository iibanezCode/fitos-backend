from datetime import timedelta
from fastapi import APIRouter, Body, Depends, Request, Response
from sqlalchemy.orm import Session
from app import clock
from app.auth.deps import current_professional, set_session_cookie
from app.config import settings
from app.db import get_db
from app.errors import ApiError
from app.models import Session as LoginSession
from app.pro import reads, service
from app.pro.gate import gate
from app.pro.schemas import AcceptBody, SignupBody
from app.security import tokens
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api/pro', tags=['professional'], dependencies=[Depends(gate), Depends(csrf_dependency)])


def require_scope(scope):
    """Dependency factory: authorize the path client for one scope on every request."""
    def check(client_id: str, professional=Depends(current_professional), db: Session = Depends(get_db)):
        return service.authorize_client(db, professional, client_id, scope)
    return check


@router.get('/invitations/by-token/{token}')
def invitation_by_token(token: str, db: Session = Depends(get_db)):
    service.sweep(db); db.commit()
    row = service.find_by_token(db, token)
    if row is None:
        raise ApiError(404, 'not_found')
    return service.link_body(db, row)


@router.post('/signup', status_code=201)
def signup(data: SignupBody, request: Request, response: Response, db: Session = Depends(get_db)):
    pro = service.signup(db, data.token, data.name, data.password, data.specialty)
    token, now = tokens.new_token(), clock.now()
    db.add(LoginSession(member_id=pro.id, token_hash=tokens.hash_token(token), rotated_at=now, created_at=now,
                        expires_at=now + timedelta(days=30), device=request.headers.get('user-agent', '')[:255] or None))
    db.commit()
    set_session_cookie(response, token, 30 * 24 * 60 * 60)
    response.set_cookie('fitos_csrf', tokens.new_token(), httponly=False, samesite='lax', secure=settings.cookie_secure, max_age=30 * 24 * 60 * 60)
    return {'professional': service.professional_body(pro)}


@router.post('/invitations/{invitation_id}/accept')
def accept(invitation_id: str, data: AcceptBody | None = Body(default=None), professional=Depends(current_professional), db: Session = Depends(get_db)):
    return service.accept_invitation(db, professional, invitation_id, bool(data and data.link_account))


@router.post('/invitations/{invitation_id}/decline')
def decline(invitation_id: str, professional=Depends(current_professional), db: Session = Depends(get_db)):
    return service.decline_invitation(db, professional, invitation_id)


@router.get('/invitations')
def invitations(professional=Depends(current_professional), db: Session = Depends(get_db)):
    return service.addressed_invitations(db, professional)


@router.get('/me')
def me(professional=Depends(current_professional)):
    return {'name': professional.display_name, 'email': professional.email, 'specialty': professional.specialty}


@router.get('/clients')
def clients(status: str = 'active', q: str | None = None, professional=Depends(current_professional), db: Session = Depends(get_db)):
    return service.list_clients(db, professional, status, q)


@router.get('/clients/{client_id}/summary')
def client_summary(client_id: str, professional=Depends(current_professional), db: Session = Depends(get_db)):
    return reads.summary(db, service.authorize_client(db, professional, client_id))


def scope_read(scope, build):
    """A read route for one scope: authorized on this request, then audited without health values."""
    def read(relation=Depends(require_scope(scope)), professional=Depends(current_professional),
             db: Session = Depends(get_db)):
        body = build(db, reads.client_of(db, relation))
        service.record_event(db, relation.member_id, 'read', professional.display_name, professional.id, scope)
        db.commit()
        return body
    return read


for _scope, _build in (('training', reads.training), ('nutrition', reads.nutrition), ('progress', reads.progress)):
    router.add_api_route(f'/clients/{{client_id}}/{_scope}', scope_read(_scope, _build), methods=['GET'])


@router.post('/clients/{client_id}/end')
def end_client(client_id: str, professional=Depends(current_professional), db: Session = Depends(get_db)):
    return service.professional_ends(db, professional, client_id)
