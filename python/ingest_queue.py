"""The photo ingest queue: submitted photos wait here until an admin decides.

Emailed photos and webedit uploads are stored, not added to a layer. An admin
reviews them in the console's Photo Queue (webapp_ingest.py) and either *uses*
one (a ``use_photo`` job adds it to a layer), *deletes* it, or emails the
sender, which also takes it off the queue.

Everything is in the private bucket, outside ``staging/``, so no session
hydrates it and CloudFront never serves it:

    {atlas}/ingest/pending/{id}/item.json     the submission (see new_item)
    {atlas}/ingest/pending/{id}/{filename}    the photo, as received
    {atlas}/ingest/discarded/{id}/...         deleted or sent back; never expires
    {atlas}/ingest/used/{id}/item.json        who added it, when, and to which layer

A waiting photo must stay private: the photo bucket's media prefix is
world-readable, so the photo is copied there only when it is used.

An item keeps the submission as it arrived (subject, body). The title, layer
and editable columns are worked out from it when the queue is *read*, so they
follow the atlas's current layers.

``item.json`` is written last and deleted first: an item exists exactly when
its item.json does.

Import-light (no boto3, duckdb or fastapi), so all of it is tested locally.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import mimetypes
import os
import re
import uuid
from datetime import datetime, timedelta, timezone

import atlas_store
import email_inlet

logger = logging.getLogger(__name__)

PENDING, DISCARDED, USED = 'pending', 'discarded', 'used'
EMAIL, WEB = 'email', 'web'                       # how it was submitted

ID_RE = re.compile(r'^[0-9a-f]{16}$')
THUMB_SIZE = (200, 200)

# A "use" claims the item until its job finishes. If that job dies without
# saying so, the item can be used again after this long.
CLAIM_TTL = timedelta(minutes=15)

IMAGE_URL_EXPIRES = 900                           # seconds

# Starting text of the emails an admin can send; both fields are editable.
RESUBMIT_EMAIL = {
    'subject': 'Please resubmit your Atlas Geophoto',
    'body': 'Please stand closer to the location you want to geotag',
}
NO_LOCATION_SUBJECT = "Your submission wasn't geotagged"
NO_LOCATION_BODY = (
    "Hi,\n\n"
    "Your photo was received but could not be added to the atlas because "
    "it doesn't contain GPS location data.\n\n"
    "To fix this, please enable location access for the Camera app:\n"
    "  iOS: Settings → Privacy & Security → Location Services → Camera → While Using\n"
    "  Android: Settings → Apps → Camera → Permissions → Location → Allow while using\n\n"
    "Once enabled, retake the photo and resend it to {address}.\n\n"
    "— {atlas} Atlas"
)


class QueueError(Exception):
    """A refusal to show the admin, with the HTTP status to send it with."""
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _now():
    return datetime.now(timezone.utc)


def _iso(when):
    return when.isoformat(timespec='seconds')


# ── Keys ─────────────────────────────────────────────────────────────────────

def folder(atlas, state, item_id=''):
    prefix = f'{atlas}/ingest/{state}/'
    return f'{prefix}{item_id}/' if item_id else prefix


def item_key(atlas, state, item_id):
    return folder(atlas, state, item_id) + 'item.json'


def check_id(item_id):
    if not isinstance(item_id, str) or not ID_RE.match(item_id):
        raise QueueError('Not a queue item.', 404)


def new_id(submission_id=None):
    """An item's id. The same ``submission_id`` always gives the same one, so
    an email processed twice (Lambda retries) queues each photo once."""
    seed = submission_id or uuid.uuid4().hex
    return hashlib.sha256(seed.encode('utf-8')).hexdigest()[:16]


def safe_filename(name):
    """A name safe in an S3 key and a URL."""
    name = re.sub(r'[^A-Za-z0-9._-]+', '_', os.path.basename(name or '')).lstrip('.')
    name = name[-100:] or 'photo.jpg'
    return 'photo_item.json' if name == 'item.json' else name


# ── Reading a photo ──────────────────────────────────────────────────────────

def thumbnail(image_bytes):
    """A small upright JPEG as a data URI, or None if the image can't be read."""
    from PIL import Image, ImageOps
    try:
        img = Image.open(io.BytesIO(image_bytes))
        img.draft('RGB', (THUMB_SIZE[0] * 2, THUMB_SIZE[1] * 2))   # fast JPEG decode
        img = ImageOps.exif_transpose(img)
        img.thumbnail(THUMB_SIZE)
        out = io.BytesIO()
        img.convert('RGB').save(out, 'JPEG', quality=75)
    except Exception as exc:
        logger.warning(f'ingest queue: no thumbnail: {exc}')
        return None
    return 'data:image/jpeg;base64,' + base64.b64encode(out.getvalue()).decode('ascii')


def read_gps(image_bytes):
    """extract_gps, but a photo it can't read is just one with no location."""
    try:
        return email_inlet.extract_gps(image_bytes)
    except Exception as exc:
        logger.warning(f'ingest queue: could not read GPS: {exc}')
        return None


# ── Adding ───────────────────────────────────────────────────────────────────

def add(s3, bucket, atlas, via, image_bytes, filename, received_at, *, sender='',
        subject='', body_text='', title=None, layer=None, fallback=None,
        submission_id=None):
    """Queue one photo; returns its item.

    ``title`` and ``layer`` are set by a web upload, which knows them; for an
    email they come from the subject and body when the queue is read.
    ``fallback`` is a (lat, lon) used when the photo has none (a point drawn
    in webedit). A submission already seen, in any state, is returned as is.
    """
    item_id = new_id(submission_id)
    if submission_id:
        for state in (PENDING, DISCARDED, USED):
            seen = atlas_store.get_json(bucket, item_key(atlas, state, item_id), s3)
            if seen:
                logger.info(f'ingest queue: {atlas}/{item_id} was already submitted ({state})')
                return seen

    gps = read_gps(image_bytes) or {}
    lat, lon = gps.get('lat'), gps.get('lon')
    located_by = 'photo' if gps else None
    if lat is None and fallback and None not in fallback:
        lat, lon = fallback
        located_by = 'drawn'
    filename = safe_filename(filename)
    item = {
        'id': item_id, 'atlas': atlas, 'via': via,
        'sender': sender or '', 'subject': subject or '', 'body_text': body_text or '',
        'title': title, 'layer': layer, 'filename': filename,
        'received_at': received_at,
        'captured_at': email_inlet.capture_time(image_bytes),
        'lat': lat, 'lon': lon, 'located_by': located_by,
        'exif': {k: v for k, v in gps.items() if k not in ('lat', 'lon')},
        'thumb': thumbnail(image_bytes),
        'claim': None, 'error': None,
    }
    s3.put_object(Bucket=bucket, Key=folder(atlas, PENDING, item_id) + filename,
                  Body=image_bytes, ContentDisposition='inline',
                  ContentType=mimetypes.guess_type(filename)[0] or 'application/octet-stream')
    _write(s3, bucket, PENDING, item)
    logger.info(f'ingest queue: {atlas}/{item_id} queued via {via}, located by {located_by}')
    return item


def _write(s3, bucket, state, item, **conditions):
    s3.put_object(Bucket=bucket, Key=item_key(item['atlas'], state, item['id']),
                  Body=json.dumps(item).encode('utf-8'), ContentType='application/json',
                  CacheControl='no-cache', **conditions)


# ── Reading the queue ────────────────────────────────────────────────────────

def pending_ids(s3, bucket, atlas):
    prefix = folder(atlas, PENDING)
    return [key[len(prefix):-len('/item.json')]
            for key in atlas_store.list_keys(bucket, prefix, s3)
            if key.endswith('/item.json')]


def count(s3, bucket, atlas):
    return len(pending_ids(s3, bucket, atlas))


def get(s3, bucket, atlas, item_id):
    check_id(item_id)
    item = atlas_store.get_json(bucket, item_key(atlas, PENDING, item_id), s3)
    if item is None:
        raise QueueError('That photo is no longer in the queue.', 404)
    return item


def point_layers(config):
    return [layer['name'] for layer in config['dataswale']['layers']
            if layer.get('geometry_type') == 'point']


def location_status(lat, lon, bbox):
    """'missing', 'outside' the atlas's bbox, or 'inside' it."""
    if lat is None or lon is None:
        return 'missing'
    inside = (bbox['south'] <= lat <= bbox['north'] and bbox['west'] <= lon <= bbox['east'])
    return 'inside' if inside else 'outside'


def proposed(config, item):
    """The title and layer an item gets if the admin changes nothing.

    ``layer`` is None when neither the submission nor the atlas's default
    names a point layer; the admin then has to pick one.
    """
    layers = point_layers(config)
    layer = item.get('layer')
    if layer is None and item['via'] == EMAIL:
        layer = email_inlet.parse_body(item['body_text'], layers, [])['layer']
    if layer not in layers:
        default = config.get('email_photo_default_layer', 'processing_sites')
        layer = default if default in layers else None
    return {'title': item.get('title') or email_inlet.parse_subject(item['subject']),
            'layer': layer}


def _claimed(item):
    claim = item.get('claim')
    return bool(claim) and _now() - datetime.fromisoformat(claim['at']) < CLAIM_TTL


def view(config, item):
    """What the console shows for one item."""
    return {
        **proposed(config, item),
        'id': item['id'], 'via': item['via'], 'sender': item['sender'],
        'can_email': bool(email_inlet.sender_address(item['sender'])),
        'filename': item['filename'], 'thumb': item['thumb'],
        'body_text': item['body_text'],
        'captured_at': item['captured_at'], 'received_at': item['received_at'],
        'lat': item['lat'], 'lon': item['lon'], 'located_by': item['located_by'],
        'location': location_status(item['lat'], item['lon'], config['dataswale']['bbox']),
        'adding': _claimed(item), 'error': item.get('error'),
    }


def listing(s3, bucket, config):
    """The whole queue, oldest first, and what the console needs to edit it."""
    atlas = config['name']
    items = []
    for item_id in pending_ids(s3, bucket, atlas):
        item = atlas_store.get_json(bucket, item_key(atlas, PENDING, item_id), s3)
        if item:                                  # else decided since the listing
            items.append(item)
    items.sort(key=lambda i: (i['received_at'], i['id']))
    return {
        'atlas': atlas, 'count': len(items),
        'items': [view(config, item) for item in items],
        'layers': point_layers(config), 'bbox': config['dataswale']['bbox'],
        'emails': {
            'resubmit': RESUBMIT_EMAIL,
            'no_location': {
                'subject': NO_LOCATION_SUBJECT,
                'body': NO_LOCATION_BODY.format(address=atlas_address(atlas), atlas=atlas)},
        },
    }


def image_url(s3, bucket, atlas, item_id):
    """A short-lived link to the full photo. A link, not the bytes, because a
    Lambda response is capped at 6 MB."""
    item = get(s3, bucket, atlas, item_id)
    return s3.generate_presigned_url(
        'get_object', Params={'Bucket': bucket,
                              'Key': folder(atlas, PENDING, item_id) + item['filename']},
        ExpiresIn=IMAGE_URL_EXPIRES)


# ── Deciding ─────────────────────────────────────────────────────────────────

def check_location(lat, lon):
    if lat is None or lon is None:
        raise QueueError('This photo has no location. Set one before using it.')
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise QueueError(f'Not a location: {lat}, {lon}')


def claim(s3, bucket, config, item_id, by, *, title=None, layer=None, lat=None, lon=None):
    """Mark an item as being added; returns the ``use_photo`` job's params.

    Anything not given is what the queue proposed. The write is conditional,
    so of two admins pressing Use at once, one gets the item.
    """
    atlas = config['name']
    check_id(item_id)
    key = item_key(atlas, PENDING, item_id)
    try:
        found = s3.get_object(Bucket=bucket, Key=key)
    except Exception as exc:
        if atlas_store.s3_error_code(exc) in atlas_store.MISSING_ERROR_CODES:
            raise QueueError('That photo is no longer in the queue.', 404)
        raise
    item = json.loads(found['Body'].read())
    if _claimed(item):
        raise QueueError('That photo is already being added.', 409)

    guess = proposed(config, item)
    layer = layer or guess['layer']
    if layer not in point_layers(config):
        raise QueueError(f'Pick a point layer (got {layer!r}).')
    if lat is None and lon is None:
        lat, lon, located_by = item['lat'], item['lon'], item['located_by']
    else:
        located_by = 'admin'
    check_location(lat, lon)

    item.update(claim={'by': by, 'at': _iso(_now())}, error=None)
    try:
        _write(s3, bucket, PENDING, item, IfMatch=found['ETag'])
    except Exception as exc:
        if atlas_store.s3_error_code(exc) in (atlas_store.PRECONDITION_ERROR_CODES
                                              | atlas_store.MISSING_ERROR_CODES):
            raise QueueError('Someone else just changed that photo. Reload the queue.', 409)
        raise
    return {'item': item_id, 'layer': layer, 'title': (title or '').strip() or guess['title'],
            'lat': lat, 'lon': lon, 'located_by': located_by, 'by': by}


def release(s3, bucket, atlas, item_id, error=None):
    """Put a claimed item back, with why it wasn't added."""
    item = atlas_store.get_json(bucket, item_key(atlas, PENDING, item_id), s3)
    if item:
        item.update(claim=None, error=error)
        _write(s3, bucket, PENDING, item)


def _remove_pending(s3, bucket, item):
    s3.delete_object(Bucket=bucket, Key=item_key(item['atlas'], PENDING, item['id']))
    s3.delete_object(Bucket=bucket,
                     Key=folder(item['atlas'], PENDING, item['id']) + item['filename'])


def discard(s3, bucket, atlas, item_id, by, reason, **record):
    """Take an item off the queue, keeping the photo and who did it."""
    item = get(s3, bucket, atlas, item_id)
    if _claimed(item):
        raise QueueError('That photo is being added right now.', 409)
    s3.copy_object(Bucket=bucket, Key=folder(atlas, DISCARDED, item_id) + item['filename'],
                   CopySource={'Bucket': bucket,
                               'Key': folder(atlas, PENDING, item_id) + item['filename']})
    _write(s3, bucket, DISCARDED,
           {**item, 'discarded': {'by': by, 'at': _iso(_now()), 'reason': reason, **record}})
    _remove_pending(s3, bucket, item)
    logger.info(f'ingest queue: {by} discarded {atlas}/{item_id} ({reason})')
    return item


# ── Emailing the sender ──────────────────────────────────────────────────────

def atlas_address(atlas):
    return f'{atlas}@fireatlas.org'


def email_sender(ses, s3, bucket, atlas, item_id, by, subject, body):
    """Email whoever sent the photo, then discard it. A failed send leaves the
    photo in the queue. Only ever called by a person: automatic replies once
    looped with the quarantine (#71)."""
    item = get(s3, bucket, atlas, item_id)
    if _claimed(item):
        raise QueueError('That photo is being added right now.', 409)
    to = email_inlet.sender_address(item['sender'])
    if not to:
        raise QueueError('This photo has no sender address to email.')
    subject, body = ' '.join((subject or '').split()), (body or '').strip()
    if not subject or not body:
        raise QueueError('The email needs a subject and a message.')
    try:
        ses.send_email(Source=atlas_address(atlas), Destination={'ToAddresses': [to]},
                       Message={'Subject': {'Data': subject, 'Charset': 'UTF-8'},
                                'Body': {'Text': {'Data': body, 'Charset': 'UTF-8'}}})
    except Exception as exc:
        logger.error(f'ingest queue: email about {atlas}/{item_id} failed: {exc}')
        raise QueueError('The email could not be sent, so the photo is still in the queue.', 502)
    discard(s3, bucket, atlas, item_id, by, 'emailed sender',
            email={'subject': subject, 'body': body})
    return to


# ── Using: the body of the use_photo job ─────────────────────────────────────

def public_photo_key(item):
    stamp = re.sub(r'[^0-9T]', '', item['received_at'][:19])
    web = 'web_' if item['via'] == WEB else ''
    return f"{item['atlas']}/media/email_photos/{web}{stamp}Z_{item['id'][:6]}_{item['filename']}"


def build_feature(config, item, params, url):
    """The point feature: the submission, with the admin's choices on top."""
    layer = next(l for l in config['dataswale']['layers'] if l['name'] == params['layer'])
    body = email_inlet.parse_body(item['body_text'], [], layer.get('editable_columns') or [])
    props = dict(body['props'])
    if body['raw']:
        props['email_body'] = body['raw']
    props['ingest_id'] = item['id']
    return email_inlet.build_feature(
        lat=params['lat'], lon=params['lon'], title=params['title'],
        sender=item['sender'] if item['via'] == EMAIL else 'web_upload',
        timestamp=item['captured_at'] or item['received_at'], image_url=url,
        body_props=props, extra_props=item['exif'])


def publish_photo(s3, bucket, photo_bucket, item):
    """Copy the photo to the public photo bucket; returns its URL."""
    key = public_photo_key(item)
    s3.copy_object(Bucket=photo_bucket, Key=key,
                   CopySource={'Bucket': bucket,
                               'Key': folder(item['atlas'], PENDING, item['id']) + item['filename']})
    return f'https://{photo_bucket}.s3.amazonaws.com/{key}'


def finish(s3, bucket, item, params, url):
    """Record a used item and take it off the queue."""
    _write(s3, bucket, USED, {**item, 'claim': None, 'used': {
        'by': params['by'], 'at': _iso(_now()), 'layer': params['layer'],
        'title': params['title'], 'lat': params['lat'], 'lon': params['lon'],
        'located_by': params['located_by'], 'image_url': url}})
    _remove_pending(s3, bucket, item)
