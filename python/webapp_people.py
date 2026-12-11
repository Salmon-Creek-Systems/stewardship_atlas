"""The People panel's API: an atlas's admins and members (atlas_users).

Every route here needs admin on the atlas it names. They are deliberately not
in atlas_auth.ROUTE_ROLES, where an unlisted route is admin-only, so an atlas
admin manages their own atlas and scs-admin manages any.

    GET  /people/{swalename}                     people and pending invites
    POST /people/{swalename}/add                 {method: google|password, role, email, username, password}
    POST /people/{swalename}/role                {username | email, role}
    POST /people/{swalename}/remove              {username | email}
"""
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import atlas_users
import webapp_auth

logger = logging.getLogger(__name__)

router = APIRouter()


class AddRequest(BaseModel):
    method: str
    role: str
    email: str = ''
    username: str = ''
    password: str = ''


class PersonRequest(BaseModel):
    username: str = ''
    email: str = ''      # a pending invite
    role: str = ''


def _actor(request: Request):
    claims = webapp_auth.session_claims(request) or {}
    return claims.get('email') or claims.get('cognito:username') or ''


def _refusal(exc: atlas_users.PeopleError):
    return JSONResponse(status_code=exc.status, content={'detail': str(exc)})


def _listing(atlas, client, pool, me=''):
    people = atlas_users.members(client, pool, atlas)
    for person in people:
        person['you'] = bool(me) and me in (person['username'], person['email'])
    return {'atlas': atlas, 'people': people, 'invites': atlas_users.atlas_invites(atlas)}


@router.get('/people/{swalename}')
async def people_list(swalename: str, request: Request):
    try:
        atlas_users.check_atlas(swalename)
        return _listing(swalename, atlas_users.cognito_client(), atlas_users.pool_id(),
                        _actor(request))
    except atlas_users.PeopleError as exc:
        return _refusal(exc)


@router.post('/people/{swalename}/add')
async def people_add(swalename: str, payload: AddRequest, request: Request):
    actor = _actor(request)
    try:
        client, pool = atlas_users.cognito_client(), atlas_users.pool_id()
        if payload.method == atlas_users.GOOGLE:
            result = atlas_users.add_google_user(client, pool, swalename, payload.role,
                                                 payload.email, invited_by=actor)
        elif payload.method == atlas_users.PASSWORD:
            result = atlas_users.add_password_user(client, pool, swalename, payload.role,
                                                   payload.username, payload.password,
                                                   payload.email)
        else:
            raise atlas_users.PeopleError('method must be google or password')
        logger.info(f'people: {actor} added {result} to {swalename} as {payload.role}')
        return {'result': result, **_listing(swalename, client, pool, actor)}
    except atlas_users.PeopleError as exc:
        return _refusal(exc)


@router.post('/people/{swalename}/role')
async def people_role(swalename: str, payload: PersonRequest, request: Request):
    actor = _actor(request)
    try:
        client, pool = atlas_users.cognito_client(), atlas_users.pool_id()
        if payload.username:
            atlas_users.set_role(client, pool, swalename, payload.username, payload.role)
        else:
            atlas_users.set_invite_role(swalename, payload.email, payload.role)
        logger.info(f'people: {actor} made {payload.username or payload.email} '
                    f'{payload.role} on {swalename}')
        return _listing(swalename, client, pool, actor)
    except atlas_users.PeopleError as exc:
        return _refusal(exc)


@router.post('/people/{swalename}/remove')
async def people_remove(swalename: str, payload: PersonRequest, request: Request):
    actor = _actor(request)
    try:
        client, pool = atlas_users.cognito_client(), atlas_users.pool_id()
        if payload.username:
            atlas_users.remove(client, pool, swalename, payload.username)
        else:
            atlas_users.cancel_invite(swalename, payload.email)
        logger.info(f'people: {actor} removed {payload.username or payload.email} from {swalename}')
        return _listing(swalename, client, pool, actor)
    except atlas_users.PeopleError as exc:
        return _refusal(exc)
