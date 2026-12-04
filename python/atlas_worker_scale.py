"""Start and stop the Fargate render worker (Phase 5b).

The worker is an ECS service that sits at zero tasks. Queueing a render job
starts it (``wake``). The worker stops itself after a spell with no work
(``try_sleep``). An alarm on the queue's visible messages also starts it, as a
backstop for a lost wake: it is slow, because SQS stops publishing metrics for
a queue idle more than 6 hours, but it means no job is stranded.

Why the API starts the worker rather than an alarm alone: with stale SQS
metrics, an alarm can take 15 minutes to notice the first job after a quiet
day, and ``/create`` would sit at "queued" for all of it.

The service is named by ``ATLAS_WORKER_CLUSTER`` and ``ATLAS_WORKER_SERVICE``.
Where they are unset (the box worker, tests), nothing here does anything.

Stdlib only; the ECS and SQS clients are passed in.
"""
import logging
import os

logger = logging.getLogger(__name__)

CLUSTER_ENV = 'ATLAS_WORKER_CLUSTER'
SERVICE_ENV = 'ATLAS_WORKER_SERVICE'

# Messages that mean work is waiting or running.
QUEUE_DEPTH_ATTRIBUTES = ('ApproximateNumberOfMessages',
                          'ApproximateNumberOfMessagesNotVisible',
                          'ApproximateNumberOfMessagesDelayed')


def worker_service(environ=None):
    """``(cluster, service)``, or ``None`` when this environment has no Fargate worker."""
    env = os.environ if environ is None else environ
    cluster, service = env.get(CLUSTER_ENV), env.get(SERVICE_ENV)
    return (cluster, service) if cluster and service else None


def wake(ecs, target) -> bool:
    """Ask for one worker task. Idempotent; never raises.

    A failure is logged and left to the alarm backstop: the job is already
    queued, and failing the request that queued it would only hide that.
    """
    if not target:
        return False
    cluster, service = target
    try:
        ecs.update_service(cluster=cluster, service=service, desiredCount=1)
        return True
    except Exception as exc:
        logger.warning(f"could not start the render worker ({service}): {exc}")
        return False


def queue_depth(sqs, queue_url) -> int:
    attrs = sqs.get_queue_attributes(QueueUrl=queue_url,
                                     AttributeNames=list(QUEUE_DEPTH_ATTRIBUTES))['Attributes']
    return sum(int(attrs.get(name, 0)) for name in QUEUE_DEPTH_ATTRIBUTES)


def try_sleep(ecs, sqs, queue_url, target) -> bool:
    """Scale the worker to zero if the queue is empty. True means: stop consuming.

    Checks the queue, scales to zero, then checks again. A job queued between
    the first check and the scale-down set the service back to one with its
    wake, which our zero just overwrote; the second check sees it and wakes the
    service again, and this worker carries on. A wake that lands after the
    second check needs no help: the service is at zero and it sets one.
    """
    if not target:
        return False
    cluster, service = target
    try:
        if queue_depth(sqs, queue_url):
            return False
        ecs.update_service(cluster=cluster, service=service, desiredCount=0)
        if queue_depth(sqs, queue_url):
            ecs.update_service(cluster=cluster, service=service, desiredCount=1)
            return False
    except Exception as exc:
        logger.warning(f"could not scale the render worker down, staying up: {exc}")
        return False
    logger.info(f"render worker idle: {service} scaled to zero")
    return True
