#!/usr/bin/env python3
"""Make, or list, partner onboarding invites (python/onboarding.py).

    scripts/make_invite.py --env prod "Mendocino Fire Safe Council" --email someone@example.org
    scripts/make_invite.py --env prod --list

Prints the invite link to send the partner. It builds one atlas, then it is
used up; it expires after --days (30). The same can be done by an scs-admin
with POST /api/onboarding/invites. Needs boto3 and the ``atlas`` profile.
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

HOSTS = {'prod': 'https://fireatlas.org'}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('partner', nargs='?', help='who the invite is for')
    ap.add_argument('--email', default='', help="the partner's email, to prefill")
    ap.add_argument('--days', type=int, default=30)
    ap.add_argument('--env', default='prod')
    ap.add_argument('--host', help='site to link to (staging: its CloudFront domain)')
    ap.add_argument('--profile', default='atlas')
    ap.add_argument('--list', action='store_true', help='list invites instead')
    args = ap.parse_args()

    os.environ['AWS_PROFILE'] = args.profile
    os.environ.setdefault('ATLAS_PRIVATE_BUCKET', f'scs-atlas-private-{args.env}')
    import onboarding  # after the env, which picks the bucket

    host = (args.host or HOSTS.get(args.env, '')).rstrip('/')
    if args.list:
        for inv in onboarding.list_invites():
            print(f"{inv['created_at']}  {inv['status']:5}  {inv.get('atlas') or '-':16}  "
                  f"{inv['partner']}  {host}/create?invite={inv['token']}")
        return
    if not args.partner:
        ap.error('say who the invite is for (or --list)')
    inv = onboarding.create_invite(args.partner, args.email, created_by='make_invite.py',
                                   days=args.days)
    print(f"{host}/create?invite={inv['token']}")
    print(f"expires {inv['expires_at']}")


if __name__ == '__main__':
    main()
