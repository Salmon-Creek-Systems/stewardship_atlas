#!/usr/bin/env python3
"""Copy the member cookie key from Secrets Manager into the member-routes store,
and make sure the refusal marker exists.

The API signs the member cookie with ``atlas/member-cookie-key-{env}`` (read at
cold start); the CloudFront viewer function checks it with the same key, which
it can only read from its KeyValueStore (``_member_cookie_key``). Run this once
after creating the secret or the store, and again after rotating the key
(then redeploy or wait for the API to cold-start; cookies signed with the old
key stop working, so people log in again).

    .venv/bin/python3 scripts/sync_member_cookie_key.py --env prod

It also writes ``_member_required`` (empty) at the private bucket's root. The
viewer function sends a refused request for a private file there; CloudFront
has no read grant on it, so S3 answers 403 and the login page comes up. Without
the object S3 answers 404 instead (CloudFront may list the bucket), and a
signed-out visitor sees "not found" rather than a login.

Needs the ``atlas`` profile and ``awscrt`` (``pip install 'botocore[crt]'``):
KeyValueStore requests are signed with SigV4A. Never prints the key.
"""
import argparse
import os
import sys

import boto3

KEY = '_member_cookie_key'
REFUSAL_MARKER = '_member_required'   # viewer_request.js REFUSED, less its slash
REGION = 'us-east-1'


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--env', required=True, choices=['prod', 'staging'])
    parser.add_argument('--profile', default=os.environ.get('AWS_PROFILE', 'atlas'))
    args = parser.parse_args()

    session = boto3.Session(profile_name=args.profile, region_name=REGION)
    secret = session.client('secretsmanager').get_secret_value(
        SecretId=f'atlas/member-cookie-key-{args.env}')['SecretString'].strip()
    if len(secret) < 32:
        sys.exit("the secret is shorter than 32 characters; refusing to use it")

    store_name = f'atlas-member-routes-{args.env}'
    store = session.client('cloudfront').describe_key_value_store(Name=store_name)
    arn = store['KeyValueStore']['ARN']

    kvs = session.client('cloudfront-keyvaluestore')
    etag = kvs.describe_key_value_store(KvsARN=arn)['ETag']
    kvs.put_key(KvsARN=arn, Key=KEY, Value=secret, IfMatch=etag)
    print(f"{KEY} written to {store_name} ({len(secret)} characters)")

    bucket = f'scs-atlas-private-{args.env}'
    session.client('s3').put_object(Bucket=bucket, Key=REFUSAL_MARKER, Body=b'',
                                    ContentType='text/plain')
    print(f"s3://{bucket}/{REFUSAL_MARKER} written")


if __name__ == '__main__':
    main()
