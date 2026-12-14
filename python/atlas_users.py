"""People on an atlas: who is an admin or a member, and changes to that.

Backs the admin console's People panel (webapp_people.py). An atlas's people
are the members of its two Cognito groups, ``{atlas}-admin`` and
``{atlas}-internal`` (atlas_auth). This module lists them and changes them;
it never deletes a Cognito user, because one person can be on several atlases.

Two ways in:

* **Google.** Cognito only creates a Google user when they first sign in, so
  there is nobody to put in a group before then. An add by email therefore
  either finds an existing user with that email and adds them now, or records
  a *pending invite*. The login callback (webapp_auth) calls ``apply_invites``
  on a Google user's first sign-in, adds them to the invited groups and drops
  the invite. Invites are applied only to Google identities: a password user
  can set their own email attribute, so an email alone is not proof.
* **Password.** The admin picks a username and password, and the account is
  created with that password as permanent (the shared-login model the pool was
  built for). An existing username is added without touching its password.

Invites live in one JSON document in the private bucket, ``INVITES_KEY``. The
``_`` prefix can't be an atlas name (slugs start with a letter).

Rules (each has a test in tests/test_atlas_users.py):
1. The last admin of an atlas can't be removed or made a member.
2. An add never changes an existing account's password.
3. ``scs-admin`` membership is never read or written here.
"""
import logging
import os
import re
from datetime import datetime, timezone

import atlas_auth
import atlas_store

logger = logging.getLogger(__name__)

INVITES_KEY = '_people/invites.json'
ROLES = (atlas_auth.ADMIN, atlas_auth.INTERNAL)
GOOGLE = 'google'
PASSWORD = 'password'

ATLAS_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_]*$')
EMAIL_RE = re.compile(r'^[^@\s"]+@[^@\s"]+\.[^@\s"]+$')
# Cognito usernames; a federated user's username is "{provider}_{id}", so a
# password account may not start like one.
USERNAME_RE = re.compile(r'^[A-Za-z0-9._@+-]{2,64}$')
FEDERATED_PREFIX_RE = re.compile(r'^(google|facebook|signinwithapple|loginwithamazon)_', re.I)
MIN_PASSWORD = 8  # the pool's policy (atlas_cloud_stack.py)


class PeopleError(Exception):
    """A refusal to show the admin, with the HTTP status to send it with."""
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def group_name(atlas, role):
    return f'{atlas}-{role}'


def check_atlas(atlas):
    if not atlas or not ATLAS_RE.match(atlas) or atlas.lower() in atlas_store.RESERVED_SITE_SEGMENTS:
        raise PeopleError(f'Not an atlas name: {atlas!r}')


def check_role(role):
    if role not in ROLES:
        raise PeopleError(f'Role must be one of {", ".join(ROLES)}')


def normalize_email(email):
    email = (email or '').strip().lower()
    if not EMAIL_RE.match(email):
        raise PeopleError('That doesn’t look like an email address.')
    return email


def _error_code(exc):
    return atlas_store.s3_error_code(exc)  # reads any botocore-shaped error


# ── Cognito ──────────────────────────────────────────────────────────────────

def cognito_client():
    import boto3
    return boto3.client('cognito-idp')


def pool_id():
    pool = os.environ.get('USER_POOL_ID')
    if not pool:
        raise PeopleError('People can’t be managed here: no user pool is configured.', 503)
    return pool


def _attrs(user):
    return {a['Name']: a['Value'] for a in user.get('Attributes') or user.get('UserAttributes') or []}


def _sign_in(user):
    if user.get('UserStatus') == 'EXTERNAL_PROVIDER' or FEDERATED_PREFIX_RE.match(user.get('Username', '')):
        return GOOGLE
    return PASSWORD


def _group_users(client, pool, group):
    users, token = [], None
    while True:
        kwargs = {'UserPoolId': pool, 'GroupName': group, 'Limit': 60}
        if token:
            kwargs['NextToken'] = token
        try:
            page = client.list_users_in_group(**kwargs)
        except Exception as exc:
            if _error_code(exc) == 'ResourceNotFoundException':
                return []  # the atlas's groups don't exist yet (#261)
            raise
        users.extend(page.get('Users', []))
        token = page.get('NextToken')
        if not token:
            return users


def ensure_groups(client, pool, atlas):
    """Create the atlas's groups if they're missing (/create atlases, #261)."""
    for role in ROLES:
        try:
            client.create_group(GroupName=group_name(atlas, role), UserPoolId=pool,
                                Description=f'{role} access to the {atlas} atlas')
            logger.info(f'people: created group {group_name(atlas, role)}')
        except Exception as exc:
            if _error_code(exc) != 'GroupExistsException':
                raise


def members(client, pool, atlas):
    """Everyone in the atlas's groups, one entry each, admins first."""
    people = {}
    for role in (atlas_auth.INTERNAL, atlas_auth.ADMIN):  # admin wins
        for user in _group_users(client, pool, group_name(atlas, role)):
            attrs = _attrs(user)
            people[user['Username']] = {
                'username': user['Username'],
                'email': attrs.get('email', ''),
                'name': attrs.get('name', ''),
                'role': role,
                'sign_in': _sign_in(user),
                'enabled': user.get('Enabled', True),
            }
    return sorted(people.values(),
                  key=lambda p: (p['role'] != atlas_auth.ADMIN, (p['email'] or p['username']).lower()))


def _admin_count(client, pool, atlas):
    return len(_group_users(client, pool, group_name(atlas, atlas_auth.ADMIN)))


def _user_groups(client, pool, username):
    groups, token = [], None
    while True:
        kwargs = {'UserPoolId': pool, 'Username': username, 'Limit': 60}
        if token:
            kwargs['NextToken'] = token
        page = client.admin_list_groups_for_user(**kwargs)
        groups.extend(g['GroupName'] for g in page.get('Groups', []))
        token = page.get('NextToken')
        if not token:
            return groups


def _get_user(client, pool, username):
    try:
        return client.admin_get_user(UserPoolId=pool, Username=username)
    except Exception as exc:
        if _error_code(exc) == 'UserNotFoundException':
            return None
        raise


def _users_with_email(client, pool, email):
    page = client.list_users(UserPoolId=pool, Filter=f'email = "{email}"', Limit=10)
    return page.get('Users', [])


def set_role(client, pool, atlas, username, role):
    """Put ``username`` in exactly one of the atlas's groups."""
    check_atlas(atlas)
    check_role(role)
    groups = _user_groups(client, pool, username)
    admin_group = group_name(atlas, atlas_auth.ADMIN)
    if (role != atlas_auth.ADMIN and admin_group in groups
            and _admin_count(client, pool, atlas) <= 1):
        raise PeopleError('This is the atlas’s only admin. Make someone else an admin first.', 409)
    ensure_groups(client, pool, atlas)
    client.admin_add_user_to_group(UserPoolId=pool, Username=username,
                                   GroupName=group_name(atlas, role))
    for other in ROLES:
        if other != role and group_name(atlas, other) in groups:
            client.admin_remove_user_from_group(UserPoolId=pool, Username=username,
                                                GroupName=group_name(atlas, other))


def remove(client, pool, atlas, username):
    """Take ``username`` off this atlas. Their account and other atlases stay."""
    check_atlas(atlas)
    groups = _user_groups(client, pool, username)
    mine = [group_name(atlas, r) for r in ROLES if group_name(atlas, r) in groups]
    if not mine:
        raise PeopleError(f'{username} isn’t on this atlas.', 404)
    if group_name(atlas, atlas_auth.ADMIN) in mine and _admin_count(client, pool, atlas) <= 1:
        raise PeopleError('This is the atlas’s only admin, so they can’t be removed.', 409)
    for group in mine:
        client.admin_remove_user_from_group(UserPoolId=pool, Username=username, GroupName=group)


def add_password_user(client, pool, atlas, role, username, password='', email=''):
    """Create a password account (or reuse an existing one) and give it ``role``.

    Returns ``{'username', 'created'}``. An existing username is only added to
    the group: its password is never changed (rule 2), so asking to set one is
    refused rather than silently ignored.
    """
    check_atlas(atlas)
    check_role(role)
    username = (username or '').strip()
    if not USERNAME_RE.match(username) or FEDERATED_PREFIX_RE.match(username):
        raise PeopleError('Usernames are 2–64 letters, numbers and . _ @ + -')
    email = normalize_email(email) if (email or '').strip() else ''
    existing = _get_user(client, pool, username)
    if existing is not None:
        if password:
            raise PeopleError(f'The username {username} is already taken. Leave the password '
                              'empty to give that existing account access, or pick another name.', 409)
        set_role(client, pool, atlas, existing['Username'], role)
        return {'username': existing['Username'], 'created': False}
    _create_account(client, pool, username, password, email)
    set_role(client, pool, atlas, username, role)
    return {'username': username, 'created': True}


def _create_account(client, pool, username, password, email):
    if len(password or '') < MIN_PASSWORD:
        raise PeopleError(f'Passwords need at least {MIN_PASSWORD} characters.')
    attributes = [{'Name': 'email', 'Value': email},
                  {'Name': 'email_verified', 'Value': 'true'}] if email else []
    client.admin_create_user(UserPoolId=pool, Username=username, UserAttributes=attributes,
                             TemporaryPassword=password, MessageAction='SUPPRESS')
    # The admin chose this password and hands it over; it is the account's
    # password, not a one-time one (the shared-login model, see the pool).
    client.admin_set_user_password(UserPoolId=pool, Username=username,
                                   Password=password, Permanent=True)


def create_password_account(client, pool, username, password, email=''):
    """A new password account in no group (onboarding: the partner signs up
    before their atlas exists). An existing username is refused, never reused."""
    username = (username or '').strip()
    if not USERNAME_RE.match(username) or FEDERATED_PREFIX_RE.match(username):
        raise PeopleError('Usernames are 2–64 letters, numbers and . _ @ + -')
    email = normalize_email(email) if (email or '').strip() else ''
    if _get_user(client, pool, username) is not None:
        raise PeopleError(f'The username {username} is taken. Pick another.', 409)
    _create_account(client, pool, username, password, email)
    return username


def add_google_user(client, pool, atlas, role, email, invited_by='', s3=None, bucket=None):
    """Give the Google account with ``email`` ``role``, now or at first sign-in.

    Returns ``{'username': ...}`` when the person has signed in before, else
    ``{'invited': email}``.
    """
    check_atlas(atlas)
    check_role(role)
    email = normalize_email(email)
    users = [u for u in _users_with_email(client, pool, email) if _sign_in(u) == GOOGLE]
    if users:
        set_role(client, pool, atlas, users[0]['Username'], role)
        return {'username': users[0]['Username']}
    ensure_groups(client, pool, atlas)
    invites = read_invites(s3, bucket)
    invites.setdefault(email, {})[atlas] = {'role': role, 'invited_by': invited_by,
                                           'invited_at': _now()}
    write_invites(invites, s3, bucket)
    return {'invited': email}


# ── Pending invites ──────────────────────────────────────────────────────────

def _bucket(bucket):
    return bucket or atlas_store.cloud_settings({})['private_bucket']


def read_invites(s3=None, bucket=None):
    """``{email: {atlas: {'role', 'invited_by', 'invited_at'}}}``."""
    doc = atlas_store.get_json(_bucket(bucket), INVITES_KEY, client=s3) or {}
    return doc.get('invites') or {}


def write_invites(invites, s3=None, bucket=None):
    invites = {e: a for e, a in invites.items() if a}
    atlas_store.upload_documents(_bucket(bucket), {INVITES_KEY: {'invites': invites}}, client=s3)


def atlas_invites(atlas, s3=None, bucket=None):
    out = [{'email': email, **entry}
           for email, atlases in read_invites(s3, bucket).items()
           for a, entry in atlases.items() if a == atlas]
    return sorted(out, key=lambda i: i['email'])


def cancel_invite(atlas, email, s3=None, bucket=None):
    check_atlas(atlas)
    email = normalize_email(email)
    invites = read_invites(s3, bucket)
    if atlas not in invites.get(email, {}):
        raise PeopleError(f'No pending invite for {email}.', 404)
    del invites[email][atlas]
    write_invites(invites, s3, bucket)


def set_invite_role(atlas, email, role, s3=None, bucket=None):
    check_atlas(atlas)
    check_role(role)
    email = normalize_email(email)
    invites = read_invites(s3, bucket)
    if atlas not in invites.get(email, {}):
        raise PeopleError(f'No pending invite for {email}.', 404)
    invites[email][atlas]['role'] = role
    write_invites(invites, s3, bucket)


def is_google_identity(claims):
    """True when an ID token is a Google sign-in (its ``identities`` claim)."""
    identities = claims.get('identities') or []
    if isinstance(identities, str):  # Cognito sends it as a JSON string in some tokens
        import json
        try:
            identities = json.loads(identities)
        except ValueError:
            return False
    return any(str(i.get('providerName', '')).lower() == GOOGLE for i in identities
               if isinstance(i, dict))


def apply_invites(claims, client=None, s3=None, bucket=None):
    """Turn a Google user's pending invites into group memberships.

    Called by the login callback. Returns the atlases joined, so the caller
    knows to refresh the token (its groups claim predates the change).
    """
    email = (claims.get('email') or '').strip().lower()
    if not email or not is_google_identity(claims):
        return []
    invites = read_invites(s3, bucket)
    pending = invites.get(email)
    if not pending:
        return []
    client = client or cognito_client()
    pool = pool_id()
    username = claims['cognito:username']
    joined = []
    for atlas, entry in sorted(pending.items()):
        try:
            ensure_groups(client, pool, atlas)
            client.admin_add_user_to_group(UserPoolId=pool, Username=username,
                                           GroupName=group_name(atlas, entry['role']))
            joined.append(atlas)
        except Exception as exc:
            logger.error(f'people: could not apply the {atlas} invite for {email}: {exc}')
    for atlas in joined:
        del pending[atlas]
    write_invites(invites, s3, bucket)
    logger.info(f'people: {email} ({username}) joined {joined} by invite')
    return joined
