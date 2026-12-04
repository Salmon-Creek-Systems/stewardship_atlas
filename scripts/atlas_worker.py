#!/usr/bin/env python3
"""The render worker: consume the render queue and run each job (Phase 4 task 4, 5b).

    ATLAS_RENDER_QUEUE_URL=https://sqs.us-east-1.amazonaws.com/…/atlas-render-staging \
    ATLAS_PRIVATE_BUCKET=… ATLAS_OUTLETS_BUCKET=… ATLAS_WORKSPACE_ROOT=… \
    ./scripts/atlas_worker.py

One job at a time. A job interrupted by a crash is redelivered by SQS and runs
again under the atlas lease. Two homes:

* Fargate (infrastructure/worker/Dockerfile): an ECS service at zero tasks
  until a job wakes it. With ATLAS_WORKER_CLUSTER and ATLAS_WORKER_SERVICE set
  it scales itself back to zero after IDLE_SECONDS without work, and exits
  (python/atlas_worker_scale.py).
* The box, under systemd (infrastructure/systemd/atlas-worker.service), which
  restarts it on a crash. No cluster or service is set, so it never exits.
"""
import logging
import os
import signal
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "python"))
import atlas_job_consumer  # noqa: E402
import atlas_worker_scale  # noqa: E402
import lambda_env  # noqa: E402


def main():
    logging.basicConfig(level=logging.INFO,
                        format='%(asctime)s %(name)s %(levelname)s %(message)s')
    queue_url = os.environ.get('ATLAS_RENDER_QUEUE_URL')
    if not queue_url:
        sys.exit("ATLAS_RENDER_QUEUE_URL is not set")
    # HOME, DuckDB's extensions and the Google service account from Secrets
    # Manager, as on Lambda. On the box the secrets aren't named, so this only
    # fills in what's missing.
    lambda_env.prepare()
    stop = threading.Event()
    # systemd and ECS stop with SIGTERM: finish the job in hand, then exit.
    # (ECS waits at most 120 s, so a deploy mid-render cuts the job; SQS
    # redelivers it.)
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    target = atlas_worker_scale.worker_service()
    ecs = None
    if target:
        import boto3
        ecs = boto3.client('ecs', region_name=os.environ.get('ATLAS_JOBS_REGION', 'us-east-1'))
    atlas_job_consumer.serve(queue_url, stop=stop, target=target, ecs=ecs)


if __name__ == '__main__':
    main()
