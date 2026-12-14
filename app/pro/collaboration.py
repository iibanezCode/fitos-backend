from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.auth.deps import current_member
from app.db import get_db
from app.mail import get_mailer
from app.pro import service
from app.pro.gate import gate
from app.pro.schemas import InvitationBody, ScopesBody
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api/collaboration', tags=['collaboration'], dependencies=[Depends(gate), Depends(csrf_dependency)])


@router.post('/invitations', status_code=201)
def create_invitation(data: InvitationBody, member=Depends(current_member), db: Session = Depends(get_db),
                      mailer=Depends(get_mailer)):
    row, token = service.create_invitation(db, member, data.email, data.scopes)
    service.send_invitation(mailer, member, row, token)
    return service.invitation_body(row)


@router.get('/invitations')
def list_invitations(member=Depends(current_member), db: Session = Depends(get_db)):
    return service.list_invitations(db, member)


@router.post('/invitations/{invitation_id}/revoke')
def revoke_invitation(invitation_id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.revoke_invitation(db, member, invitation_id)


@router.get('/relations')
def list_relations(member=Depends(current_member), db: Session = Depends(get_db)):
    return service.list_relations(db, member)


@router.put('/relations/{relation_id}/scopes')
def change_scopes(relation_id: str, data: ScopesBody, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.change_scopes(db, member, relation_id, data.scopes)


@router.post('/relations/{relation_id}/revoke')
def revoke_relation(relation_id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.member_ends(db, member, relation_id)


@router.get('/audit')
def audit(cursor: str | None = None, member=Depends(current_member), db: Session = Depends(get_db)):
    return service.list_events(db, member, cursor)
