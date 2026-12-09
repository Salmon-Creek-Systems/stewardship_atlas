#!/usr/bin/env python3
"""Rebuild the site STAC catalog (``catalog/catalog.json``) from a bucket listing.

Each publish does this itself (``federation_sources.update_site_catalog``).
Run it once to backfill, or after an atlas is removed, to list every atlas
that has a published root Catalog. Needs the repo ``.venv`` (boto3) and the
``atlas`` AWS profile.

    .venv/bin/python3 scripts/rebuild_site_catalog.py --dry-run
    .venv/bin/python3 scripts/rebuild_site_catalog.py --base-url https://fireatlas.org
    .venv/bin/python3 scripts/rebuild_site_catalog.py --bucket scs-atlas-outlets-staging \\
        --base-url https://<staging-distribution>.cloudfront.net

Defaults are ``atlas_store.cloud_settings``: the ``ATLAS_OUTLETS_BUCKET`` and
``ATLAS_PUBLIC_BASE_URL`` environment variables, else prod. Prod's API sets
the base URL to ``https://fireatlas.org``; the code default is the older
``next.`` host, so pass ``--base-url`` for prod to match what publish writes.
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))

import atlas_store  # noqa: E402
import federation_sources  # noqa: E402


def main():
    settings = atlas_store.cloud_settings({})
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--bucket', default=settings['outlets_bucket'])
    ap.add_argument('--base-url', default=settings['public_base_url'])
    ap.add_argument('--profile', default=os.environ.get('AWS_PROFILE', 'atlas'))
    ap.add_argument('--dry-run', action='store_true', help="list atlases; write nothing")
    args = ap.parse_args()

    import boto3
    client = boto3.Session(profile_name=args.profile).client('s3')
    if args.dry_run:
        roots = federation_sources.scan_atlas_roots(args.bucket, client=client)
        for name, root in sorted(roots.items()):
            print(f"{name}\t{'bbox' if root.get('atlas:bbox') else 'no bbox (publish to add)'}")
        print(f"{len(roots)} atlas(es) would be listed in s3://{args.bucket}/"
              f"{federation_sources.SITE_CATALOG_KEY}")
        return
    site = federation_sources.rebuild_site_catalog(args.bucket, args.base_url, client=client)
    atlases = federation_sources.atlases_from_site_catalog(site)
    print(f"Wrote s3://{args.bucket}/{federation_sources.SITE_CATALOG_KEY}: "
          f"{', '.join(a['id'] for a in atlases)}")


if __name__ == '__main__':
    main()
