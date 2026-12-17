"""Partner onboarding: invite links, the onboarding form, and the first admin.

A new partner gets an invite link, ``/create?invite={token}``. The create page
then walks them through: name the atlas, make an account (Google, or a
username and password), fill in the partner onboarding Google Form, draw the
area, pick a starter, build. The partner becomes the new atlas's first admin.

Plain ``/create`` (no invite) is unchanged and stays scs-admin only.

The Google Form stays the form: nothing here copies its questions. The page
embeds it prefilled with the atlas ID, and the API checks the form's response
sheet for a row with that atlas ID before it will build. Settings are in
``configuration/onboarding.json`` (``load_settings``).

Invites are one JSON document each in the private bucket at
``_onboarding/invites/{token}.json`` (``_`` can't start an atlas name):

    {token, partner, email, created_by, created_at, expires_at,
     status: open|used, account, atlas, job_id, used_by, used_at}

Rules (each has a test in tests/test_onboarding.py):
1. An invite builds one atlas, then it is used.
2. An invite makes at most one password account.
3. The build needs a login and, unless the settings say otherwise, a form
   response with the atlas ID.
"""
import json
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

import atlas_store

logger = logging.getLogger(__name__)

INVITE_PREFIX = '_onboarding/invites/'
TOKEN_RE = re.compile(r'^[A-Za-z0-9_-]{16,64}$')
OPEN = 'open'
USED = 'used'
DEFAULT_DAYS = 30
SETTINGS_FILE = 'onboarding.json'


class OnboardingError(Exception):
    """A refusal to show the partner, with the HTTP status to send it with."""
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _now():
    return datetime.now(timezone.utc)


def _stamp(when):
    return when.strftime('%Y-%m-%dT%H:%M:%SZ')


def _parse(stamp):
    return datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)


def _bucket(bucket):
    return bucket or atlas_store.cloud_settings({})['private_bucket']


def invite_key(token):
    return f'{INVITE_PREFIX}{token}.json'


# ── Settings ─────────────────────────────────────────────────────────────────

def load_settings(config_dir=None):
    """``configuration/onboarding.json``.

    ``form_url``          the form's ``…/viewform`` link
    ``prefill``           {"atlas_id", "atlas_name", "atlas_link", "organization",
                          "email": "entry.N"}; a missing or null entry is just
                          not prefilled
    ``response_sheet_id`` the form's response spreadsheet (shared with the
                          gspread service account)
    ``atlas_id_column``   that sheet's header for the atlas-ID question
    ``require_form``      false skips the response check (testing only)
    """
    if config_dir is None:
        import atlas
        config_dir = atlas.shared_config_directory()
    path = Path(config_dir) / SETTINGS_FILE
    with open(path) as f:
        settings = json.load(f)
    settings.setdefault('prefill', {})
    settings.setdefault('atlas_id_column', 'Atlas ID')
    settings.setdefault('require_form', True)
    return settings


def form_link(settings, slug='', name='', email='', link='', organization='', embedded=True):
    """The form's URL, prefilled with what the page already knows.

    The create page builds the same link in JavaScript (formLink in
    templates/create_atlas.html); this one is for tests and scripts.
    """
    from urllib.parse import urlencode
    params = {}
    if embedded:
        params['embedded'] = 'true'
    params['usp'] = 'pp_url'
    for field, value in (('atlas_id', slug), ('atlas_name', name), ('email', email),
                         ('atlas_link', link), ('organization', organization)):
        entry = (settings.get('prefill') or {}).get(field)
        if entry and value:
            params[entry] = value
    return f"{settings['form_url']}?{urlencode(params)}"


# ── Invites ──────────────────────────────────────────────────────────────────

def check_token(token):
    if not token or not TOKEN_RE.match(token):
        raise OnboardingError('That invite link isn’t valid.', 404)


def create_invite(partner, email='', created_by='', days=DEFAULT_DAYS, s3=None, bucket=None):
    """Write a new open invite and return it. ``partner`` is who it's for."""
    partner = (partner or '').strip()
    if not partner:
        raise OnboardingError('Say who the invite is for.')
    now = _now()
    invite = {
        'token': secrets.token_urlsafe(18),
        'partner': partner,
        'email': (email or '').strip().lower(),
        'created_by': created_by,
        'created_at': _stamp(now),
        'expires_at': _stamp(now + timedelta(days=int(days))),
        'status': OPEN,
    }
    save_invite(invite, s3, bucket)
    logger.info(f"onboarding: invite {invite['token'][:6]}… for {partner} by {created_by}")
    return invite


def save_invite(invite, s3=None, bucket=None):
    atlas_store.upload_documents(_bucket(bucket), {invite_key(invite['token']): invite}, client=s3)


def get_invite(token, s3=None, bucket=None):
    check_token(token)
    invite = atlas_store.get_json(_bucket(bucket), invite_key(token), client=s3)
    if not invite:
        raise OnboardingError('That invite link isn’t valid.', 404)
    return invite


def is_expired(invite, now=None):
    return (now or _now()) >= _parse(invite['expires_at'])


def open_invite(token, s3=None, bucket=None):
    """The invite, if it can still build an atlas; else an OnboardingError."""
    invite = get_invite(token, s3, bucket)
    if invite.get('status') == USED:
        raise OnboardingError(f"This invite already built the {invite.get('atlas')} atlas.", 409)
    if is_expired(invite):
        raise OnboardingError('This invite has expired. Ask Salmon Creek Systems for a new one.', 410)
    return invite


def list_invites(s3=None, bucket=None):
    client = s3 or atlas_store._s3()
    bucket = _bucket(bucket)
    invites = []
    for key in atlas_store.list_keys(bucket, INVITE_PREFIX, client=client):
        invite = atlas_store.get_json(bucket, key, client=client)
        if invite:
            invites.append(invite)
    return sorted(invites, key=lambda i: i.get('created_at', ''), reverse=True)


def public_view(invite):
    """What the create page may see: not who made it, not the account name."""
    return {
        'partner': invite['partner'],
        'email': invite.get('email', ''),
        'status': USED if invite.get('status') == USED else ('expired' if is_expired(invite) else OPEN),
        'expires_at': invite['expires_at'],
        'atlas': invite.get('atlas'),
        'has_account': bool(invite.get('account')),
    }


# ── The partner's account ────────────────────────────────────────────────────

def make_account(token, username, password, email='', client=None, pool=None, s3=None, bucket=None):
    """A password account for the invite's partner, in no atlas group yet.

    The build adds it to the new atlas's admin group. One per invite (rule 2),
    and never an existing username: an invite must not be a way to take over
    someone else's account.
    """
    import atlas_users
    invite = open_invite(token, s3, bucket)
    if invite.get('account'):
        raise OnboardingError(f"This invite already made the account {invite['account']}. "
                              'Sign in with it.', 409)
    client = client or atlas_users.cognito_client()
    pool = pool or atlas_users.pool_id()
    try:
        atlas_users.create_password_account(client, pool, username, password, email)
    except atlas_users.PeopleError as exc:
        raise OnboardingError(str(exc), exc.status)
    invite['account'] = username.strip()
    invite['account_at'] = _stamp(_now())
    save_invite(invite, s3, bucket)
    logger.info(f"onboarding: invite {token[:6]}… made account {invite['account']}")
    return invite['account']


# ── The form ─────────────────────────────────────────────────────────────────

def _sheet_rows(sheet_id):
    import gspread
    gc = gspread.service_account()
    return gc.open_by_key(sheet_id).sheet1.get_all_values()


def form_submitted(settings, slug, rows=None):
    """True when the form's response sheet has a row naming ``slug`` in
    ``atlas_id_column`` (the slug itself, or the atlas link, ``names_slug``).

    ``rows`` is the sheet as a list of rows, header first (for tests).
    """
    if not settings.get('require_form', True):
        return True
    if rows is None:
        sheet_id = settings.get('response_sheet_id')
        if not sheet_id:
            raise OnboardingError('The onboarding form isn’t connected yet. '
                                  'Ask Salmon Creek Systems.', 503)
        try:
            rows = _sheet_rows(sheet_id)
        except Exception as exc:
            logger.error(f'onboarding: reading the response sheet failed: {exc}')
            raise OnboardingError('Couldn’t check the form just now. Try again in a minute.', 503)
    if not rows:
        return False
    header = [h.strip().lower() for h in rows[0]]
    column = settings.get('atlas_id_column', 'Atlas ID').strip().lower()
    if column not in header:
        logger.error(f"onboarding: the response sheet has no '{settings.get('atlas_id_column')}' column")
        raise OnboardingError('The onboarding form isn’t connected right. '
                              'Ask Salmon Creek Systems.', 503)
    i = header.index(column)
    return any(len(row) > i and names_slug(row[i], slug) for row in rows[1:])


def names_slug(cell, slug):
    """True when a response cell is ``slug``, or a link with ``slug`` as a path
    segment (the prefilled ``https://fireatlas.org/{slug}/``). Case-insensitive."""
    from urllib.parse import urlparse
    cell, want = (cell or '').strip().lower(), slug.strip().lower()
    if not want:
        return False
    if cell == want:
        return True
    path = urlparse(cell if '://' in cell else 'https://' + cell).path
    return want in [seg for seg in path.split('/') if seg]


# ── Build ────────────────────────────────────────────────────────────────────

def grant_admin(slug, username, client=None, pool=None):
    """Make the partner the new atlas's first admin (and create its groups, #261).

    Done in the API request, not the create job: the render worker has no
    Cognito permissions.
    """
    import atlas_users
    client = client or atlas_users.cognito_client()
    pool = pool or atlas_users.pool_id()
    atlas_users.ensure_groups(client, pool, slug)
    client.admin_add_user_to_group(UserPoolId=pool, Username=username,
                                   GroupName=atlas_users.group_name(slug, 'admin'))


def grant_admin_by_email(slug, email, invited_by='', client=None, pool=None):
    """Make the Google account with ``email`` the new atlas's admin: now, if it
    has signed in before, else at its first Google sign-in (the People panel's
    pending invites, ``atlas_users.add_google_user``). Returns that call's
    ``{'username'}`` or ``{'invited'}``."""
    import atlas_users
    client = client or atlas_users.cognito_client()
    pool = pool or atlas_users.pool_id()
    return atlas_users.add_google_user(client, pool, slug, 'admin', email, invited_by=invited_by)


def mark_used(invite, slug, job_id, username, s3=None, bucket=None):
    invite.update(status=USED, atlas=slug, job_id=job_id, used_by=username,
                  used_at=_stamp(_now()))
    save_invite(invite, s3, bucket)
    return invite
