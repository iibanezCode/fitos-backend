from fastapi import APIRouter, Body, Depends, Query, Request, Response
from sqlalchemy.orm import Session
from pydantic import BaseModel
from app.auth.deps import current_member, optional_member
from app.mail import get_mailer
from app.community import blocks, friends, profiles, reports, service
from app.community.schemas import Accepted, Blocks, Created, Friends, OwnProfile, Preview, Requests, SeenProfile, SentRequest
from app.errors import ApiError
from app.security import throttle
from app.db import get_db
from app.security.csrf import csrf_dependency

router = APIRouter(prefix='/api/community', tags=['community'], dependencies=[Depends(csrf_dependency)])


class HandleBody(BaseModel):
    handle: str


@router.get('/profile', response_model=OwnProfile)
def get_profile(member=Depends(current_member), db: Session = Depends(get_db)):
    return service.serialize(member, service.find(db, member))


@router.get('/profile/preview', response_model=Preview, response_model_by_alias=True, responses={422: {'description': 'invalid_request'}})
def get_preview(as_: str | None = Query(None, alias='as'), member=Depends(current_member), db: Session = Depends(get_db)):
    if as_ not in ('friend', 'public'):
        raise ApiError(422, 'invalid_request')
    row = service.find(db, member)
    body = profiles.seen_by(db, row, 'friend' if as_ == 'friend' else 'none') if row is not None else None
    if body is not None:
        body.pop('relation')
    return {'as': as_, 'visible': body is not None, 'profile': body}


NO_STORE = {'Cache-Control': 'private, no-store', 'X-Robots-Tag': 'noindex, nofollow'}


def lookup_error(status, code, **extra):
    error = ApiError(status, code, **extra)
    error.headers = NO_STORE
    return error


def ip_limit(request, make_error=ApiError):
    wait = throttle.ip_wait(request.client.host if request.client else '')
    if wait:
        raise make_error(429, 'rate_limited', retry_after_s=wait)


@router.get('/profiles/{handle}', response_model=SeenProfile, response_model_exclude_unset=True,
            responses={404: {'description': 'not_found'}, 429: {'description': 'rate_limited'}})
def get_profile_of(handle: str, request: Request, response: Response, member=Depends(optional_member),
                   db: Session = Depends(get_db)):
    ip_limit(request, lookup_error)
    row = profiles.by_handle(db, handle)
    rel = profiles.relation(db, member.id if member else None, row.member_id) if row is not None else 'none'
    body = profiles.seen_by(db, row, rel, member.id if member else None)
    if body is None:
        raise lookup_error(404, 'not_found')
    response.headers.update(NO_STORE)
    return body


@router.put('/profile', response_model=OwnProfile,
            responses={422: {'description': 'invalid_profile, public_profile_disabled or invalid_request'}})
def put_profile(raw=Body(...), member=Depends(current_member), db: Session = Depends(get_db)):
    return service.save_profile(db, member, raw)


@router.put('/handle', response_model=OwnProfile,
            responses={409: {'description': 'handle_taken'}, 422: {'description': 'invalid_handle'},
                       429: {'description': 'handle_change_too_soon or rate_limited'}})
def put_handle(body: HandleBody, request: Request, member=Depends(current_member), db: Session = Depends(get_db)):
    ip_limit(request)
    return service.set_handle(db, member, body.handle)


class RequestBody(BaseModel):
    handle: str


@router.post('/friend-requests', status_code=201, response_model=SentRequest,
             responses={404: {'description': 'not_found'}, 409: {'description': 'handle_required, request_exists, request_incoming, already_friends or friend_limit'},
                        422: {'description': 'self_request'}, 429: {'description': 'rate_limited'}})
def post_friend_request(body: RequestBody, request: Request, member=Depends(current_member), db: Session = Depends(get_db)):
    ip_limit(request)
    return friends.send_request(db, member, body.handle)


@router.get('/friend-requests', response_model=Requests)
def get_friend_requests(member=Depends(current_member), db: Session = Depends(get_db)):
    return friends.list_requests(db, member)


@router.post('/friend-requests/{request_id}/accept', response_model=Accepted,
             responses={404: {'description': 'not_found'}, 409: {'description': 'not_pending or friend_limit'}})
def accept_friend_request(request_id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    return friends.accept(db, member, request_id)


@router.post('/friend-requests/{request_id}/decline', status_code=204, response_class=Response,
             responses={404: {'description': 'not_found'}, 409: {'description': 'not_pending'}})
def decline_friend_request(request_id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    friends.resolve(db, member, request_id, 'recipient_id', 'declined')
    return Response(status_code=204)


@router.delete('/friend-requests/{request_id}', status_code=204, response_class=Response,
               responses={404: {'description': 'not_found'}, 409: {'description': 'not_pending'}})
def cancel_friend_request(request_id: str, member=Depends(current_member), db: Session = Depends(get_db)):
    friends.resolve(db, member, request_id, 'sender_id', 'cancelled')
    return Response(status_code=204)


@router.get('/friends', response_model=Friends)
def get_friends(member=Depends(current_member), db: Session = Depends(get_db)):
    return friends.list_friends(db, member)


@router.delete('/friends/{handle}', status_code=204, response_class=Response, responses={404: {'description': 'not_found'}})
def delete_friend(handle: str, member=Depends(current_member), db: Session = Depends(get_db)):
    friends.remove_friend(db, member, handle)
    return Response(status_code=204)


@router.get('/blocks', response_model=Blocks)
def get_blocks(member=Depends(current_member), db: Session = Depends(get_db)):
    return blocks.list_blocks(db, member)


@router.put('/blocks/{handle}', status_code=204, response_class=Response,
            responses={404: {'description': 'not_found'}, 422: {'description': 'self_block'}})
def put_block(handle: str, member=Depends(current_member), db: Session = Depends(get_db)):
    blocks.create(db, member, handle)
    return Response(status_code=204)


@router.delete('/blocks/{handle}', status_code=204, response_class=Response, responses={404: {'description': 'not_found'}})
def delete_block(handle: str, member=Depends(current_member), db: Session = Depends(get_db)):
    blocks.remove(db, member, handle)
    return Response(status_code=204)


@router.post('/reports', status_code=201, response_model=Created,
             responses={404: {'description': 'not_found'}, 409: {'description': 'report_open'},
                        422: {'description': 'invalid_report, self_report or invalid_request'},
                        429: {'description': 'rate_limited'}})
def post_report(raw=Body(...), member=Depends(current_member), db: Session = Depends(get_db), mailer=Depends(get_mailer)):
    return reports.create(db, member, raw, mailer)
