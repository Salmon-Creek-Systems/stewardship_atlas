"""Onboarding routes (onboarding.py): invite links for new partners.

    GET  /onboarding/invite/{token}                 the invite, for the create page   PUBLIC
    POST /onboarding/account/{token}                {username, password, email}       PUBLIC, invite-gated
    GET  /onboarding/form_status/{token}?slug=      has the form been sent for slug   PUBLIC, invite-gated
    GET  /onboarding/invites                        every invite                      scs-admin
    POST /onboarding/invites                        {partner, email, days}            scs-admin

The build itself is /onboarding/create/{token} in webapp.py, beside
/create_atlas, whose job code it shares. The two invite admin routes name no
atlas and are not in atlas_auth.ROUTE_ROLES, so only scs-admin may use them.
"""
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import onboarding
import webapp_auth

logger = logging.getLogger(__name__)

router = APIRouter()


class AccountRequest(BaseModel):
    username: str
    password: str
    email: str = ''


class InviteRequest(BaseModel):
    partner: str
    email: str = ''
    days: int = onboarding.DEFAULT_DAYS


def _refusal(exc: onboarding.OnboardingError):
    return JSONResponse(status_code=exc.status, content={'detail': str(exc)})


def _form_settings():
    """The bits of the settings the page needs to show the form."""
    settings = onboarding.load_settings()
    return {'form_url': settings.get('form_url'),
            'prefill': settings.get('prefill') or {},
            'required': bool(settings.get('require_form', True))}


@router.get('/onboarding/invite/{token}')
async def invite_view(token: str):
    try:
        invite = onboarding.get_invite(token)
    except onboarding.OnboardingError as exc:
        return _refusal(exc)
    return {**onboarding.public_view(invite), 'form': _form_settings()}


@router.post('/onboarding/account/{token}')
async def invite_account(token: str, payload: AccountRequest):
    try:
        username = onboarding.make_account(token, payload.username, payload.password,
                                           payload.email)
    except onboarding.OnboardingError as exc:
        return _refusal(exc)
    return {'status': 'created', 'username': username}


@router.get('/onboarding/form_status/{token}')
async def invite_form_status(token: str, slug: str):
    try:
        onboarding.open_invite(token)
        submitted = onboarding.form_submitted(onboarding.load_settings(), slug)
    except onboarding.OnboardingError as exc:
        return _refusal(exc)
    return {'slug': slug, 'submitted': submitted}


@router.get('/onboarding/invites')
async def invites_list():
    return {'invites': onboarding.list_invites()}


@router.post('/onboarding/invites')
async def invites_create(payload: InviteRequest, request: Request):
    claims = webapp_auth.session_claims(request) or {}
    actor = claims.get('email') or claims.get('cognito:username') or 'unknown'
    try:
        invite = onboarding.create_invite(payload.partner, payload.email, actor, payload.days)
    except onboarding.OnboardingError as exc:
        return _refusal(exc)
    return {**invite, 'link': f"/create?invite={invite['token']}"}
