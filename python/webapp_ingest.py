"""Photo ingest routes: submissions in, and the admin's queue (ingest_queue).

    POST /ingest/email_photo                      a photo from the email Lambda     service token
    POST /ingest/web_photo                        a photo from webedit              atlas member
    GET  /ingest/queue/{swalename}                the queue, and what edits it      admin
    GET  /ingest/queue/{swalename}/count          how many are waiting              admin
    GET  /ingest/queue/{swalename}/{item}/image   {url}: short-lived, full photo    admin
    POST /ingest/queue/{swalename}/{item}/discard                                   admin
    POST /ingest/queue/{swalename}/{item}/email   {subject, body}: send, discard    admin
    POST /ingest/queue/{swalename}/{item}/use     in webapp.py: it queues a job     admin

Submitting only stores the photo: it takes no lease and touches no layer. The
queue routes are deliberately not in atlas_auth.ROUTE_ROLES, where an unlisted
route is admin-only.
"""
import base64
import logging
import os
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import asset_inputs
import atlas_auth
import atlas_session
import atlas_store
import email_inlet
import ingest_queue
import webapp_auth

logger = logging.getLogger(__name__)

router = APIRouter()


class EmailPhotoPayload(BaseModel):
    subject: str
    sender: str
    atlas_name: str
    image_data: Optional[str] = None   # base64-encoded image bytes
    image_key: Optional[str] = None    # or a key staged in the ingress bucket
    filename: str
    received_at: str
    body_text: Optional[str] = None
    submission_id: Optional[str] = None   # the same for every retry of one photo


class WebPhotoPayload(BaseModel):
    atlas_name: str
    layer_name: str
    image_data: str       # base64-encoded image bytes
    filename: str
    fallback_lat: Optional[float] = None
    fallback_lon: Optional[float] = None


class EmailSenderRequest(BaseModel):
    subject: str
    body: str


def clients():
    """(s3, private bucket). Tests replace this."""
    return atlas_store._s3(), atlas_store.cloud_settings({})['private_bucket']


def ses_client():
    import boto3
    return boto3.client('ses', region_name='us-east-1')


def atlas_config(atlas, purpose):
    """Just the atlas's config; an unknown atlas raises AtlasNotSeeded (404)."""
    with atlas_session.open_session(atlas, purpose=purpose, read_only=True,
                                    wanted=asset_inputs.wanted(asset_inputs.ALWAYS)) as session:
        return session.config


def actor(request: Request):
    claims = webapp_auth.session_claims(request) or {}
    return claims.get('email') or claims.get('cognito:username') or 'unknown'


def refusal(exc: ingest_queue.QueueError):
    return JSONResponse(status_code=exc.status, content={'detail': str(exc)})


def email_photo_bytes(payload, s3):
    """The image, from the staged key or the inline base64."""
    if payload.image_key is not None:
        if not email_inlet.staged_image_key_ok(payload.image_key):
            raise HTTPException(status_code=400, detail="image_key is not a staged image")
        bucket = os.environ.get("ATLAS_INGRESS_BUCKET", email_inlet.DEFAULT_INGRESS_BUCKET)
        return s3.get_object(Bucket=bucket, Key=payload.image_key)["Body"].read()
    if payload.image_data is not None:
        return base64.b64decode(payload.image_data)
    raise HTTPException(status_code=400, detail="Send image_data or image_key")


def _queued(item):
    """The answer to a submission. 'ok' is what the email Lambda and webedit
    pages built before the queue look for."""
    return {'status': 'ok', 'queued': True, 'id': item['id'],
            'lat': item['lat'], 'lon': item['lon'],
            'detail': 'Waiting for an admin to review it.'}


# ── Submissions ──────────────────────────────────────────────────────────────

@router.post('/ingest/email_photo')
async def ingest_email_photo(payload: EmailPhotoPayload):
    # Anyone may email a photo (#61); nothing reaches a layer unreviewed.
    atlas_config(payload.atlas_name, 'ingest email_photo (config)')   # the atlas exists
    s3, bucket = clients()
    item = ingest_queue.add(
        s3, bucket, payload.atlas_name, ingest_queue.EMAIL,
        email_photo_bytes(payload, s3), payload.filename, payload.received_at,
        sender=payload.sender, subject=payload.subject, body_text=payload.body_text,
        submission_id=payload.submission_id)
    return _queued(item)


@router.post('/ingest/web_photo')
async def ingest_web_photo(payload: WebPhotoPayload, request: Request):
    # PUBLIC in ROUTE_ROLES only because the atlas is named in the body.
    webapp_auth.require(request, atlas_auth.INTERNAL, payload.atlas_name)
    config = atlas_config(payload.atlas_name, 'ingest web_photo (config)')
    if payload.layer_name not in ingest_queue.point_layers(config):
        raise HTTPException(status_code=400, detail=f"Not a point layer: {payload.layer_name}")
    s3, bucket = clients()
    item = ingest_queue.add(
        s3, bucket, payload.atlas_name, ingest_queue.WEB,
        base64.b64decode(payload.image_data), payload.filename,
        datetime.now(timezone.utc).isoformat(),
        sender=actor(request), title=os.path.splitext(payload.filename)[0],
        layer=payload.layer_name, fallback=(payload.fallback_lat, payload.fallback_lon))
    return _queued(item)


# ── The queue ────────────────────────────────────────────────────────────────

@router.get('/ingest/queue/{swalename}')
async def queue_list(swalename: str):
    s3, bucket = clients()
    return ingest_queue.listing(s3, bucket, atlas_config(swalename, 'photo queue (config)'))


@router.get('/ingest/queue/{swalename}/count')
async def queue_count(swalename: str):
    s3, bucket = clients()
    return {'count': ingest_queue.count(s3, bucket, swalename)}


@router.get('/ingest/queue/{swalename}/{item}/image')
async def queue_image(swalename: str, item: str):
    s3, bucket = clients()
    try:
        return {'url': ingest_queue.image_url(s3, bucket, swalename, item)}
    except ingest_queue.QueueError as exc:
        return refusal(exc)


@router.post('/ingest/queue/{swalename}/{item}/discard')
async def queue_discard(swalename: str, item: str, request: Request):
    s3, bucket = clients()
    try:
        ingest_queue.discard(s3, bucket, swalename, item, actor(request), 'deleted')
        return {'status': 'ok', 'count': ingest_queue.count(s3, bucket, swalename)}
    except ingest_queue.QueueError as exc:
        return refusal(exc)


@router.post('/ingest/queue/{swalename}/{item}/email')
async def queue_email(swalename: str, item: str, payload: EmailSenderRequest, request: Request):
    s3, bucket = clients()
    try:
        to = ingest_queue.email_sender(ses_client(), s3, bucket, swalename, item,
                                       actor(request), payload.subject, payload.body)
        return {'status': 'ok', 'sent_to': to,
                'count': ingest_queue.count(s3, bucket, swalename)}
    except ingest_queue.QueueError as exc:
        return refusal(exc)
