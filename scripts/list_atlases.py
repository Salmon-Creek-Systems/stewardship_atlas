#!/usr/bin/env python3
"""Print the current atlases to stdout, one name per line, sorted.

    scripts/list_atlases.py                  # every atlas in prod
    scripts/list_atlases.py --env staging
    scripts/list_atlases.py --published      # only those with a published version
    scripts/list_atlases.py --active         # config_checks.ACTIVE_ATLASES; no AWS

What counts as an atlas is ``superadmin.list_atlases``, the same list the
/superadmin page shows: a private-bucket prefix holding ``staging/atlas.geojson``.
An atlas still being created is missing until its job finishes.

Needs boto3 and the ``atlas`` profile (or --profile), except with --active.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))
import config_checks  # noqa: E402
import superadmin  # noqa: E402


def atlas_names(client, env, published=False):
    rows = superadmin.list_atlases(client, f'scs-atlas-private-{env}', f'scs-atlas-outlets-{env}')
    return sorted(row['name'] for row in rows if row['current_version'] or not published)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--env', default='prod', choices=('prod', 'staging'))
    ap.add_argument('--profile', default='atlas')
    which = ap.add_mutually_exclusive_group()
    which.add_argument('--published', action='store_true', help='only atlases with a published version')
    which.add_argument('--active', action='store_true', help='the hardcoded ACTIVE_ATLASES list; no AWS')
    args = ap.parse_args(argv)

    if args.active:
        names = sorted(config_checks.ACTIVE_ATLASES)
    else:
        import boto3
        client = boto3.Session(profile_name=args.profile).client('s3')
        names = atlas_names(client, args.env, published=args.published)
    for name in names:
        print(name)


if __name__ == '__main__':
    main()
