"""The Fargate render worker's start and stop (Phase 5b), against fakes."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent))

import atlas_job_consumer as consumer  # noqa: E402
import atlas_jobs as jobs  # noqa: E402
import atlas_worker_scale as scale  # noqa: E402
from fake_s3 import FakeS3  # noqa: E402

TARGET = ('atlas-cluster', 'atlas-worker')
QURL = 'https://sqs.us-east-1.amazonaws.com/123/atlas-render-staging'


class FakeEcs:
    def __init__(self, fail=False, on_update=None):
        self.desired, self.calls, self.fail, self.on_update = None, [], fail, on_update

    def update_service(self, cluster, service, desiredCount):
        if self.fail:
            raise RuntimeError('AccessDenied')
        self.calls.append(desiredCount)
        self.desired = desiredCount
        if self.on_update:
            self.on_update(desiredCount)


class FakeSqs:
    """Depth is the visible count; depths, when given, are returned in turn."""
    def __init__(self, depths=None):
        self.queue, self.depths = [], list(depths or [])

    def get_queue_attributes(self, QueueUrl, AttributeNames):
        depth = self.depths.pop(0) if self.depths else len(self.queue)
        return {'Attributes': {'ApproximateNumberOfMessages': str(depth),
                               'ApproximateNumberOfMessagesNotVisible': '0',
                               'ApproximateNumberOfMessagesDelayed': '0'}}

    def send_message(self, QueueUrl, MessageBody):
        self.queue.append({'Body': MessageBody, 'ReceiptHandle': f"r{len(self.queue)}"})

    def receive_message(self, QueueUrl, MaxNumberOfMessages, WaitTimeSeconds):
        return {'Messages': self.queue[:1]} if self.queue else {}

    def delete_message(self, QueueUrl, ReceiptHandle):
        self.queue = [m for m in self.queue if m['ReceiptHandle'] != ReceiptHandle]

    def change_message_visibility(self, QueueUrl, ReceiptHandle, VisibilityTimeout):
        pass


class TestWorkerService(unittest.TestCase):
    def test_named_by_env(self):
        env = {scale.CLUSTER_ENV: 'c', scale.SERVICE_ENV: 's'}
        self.assertEqual(scale.worker_service(env), ('c', 's'))

    def test_box_has_none(self):
        self.assertIsNone(scale.worker_service({}))
        self.assertIsNone(scale.worker_service({scale.CLUSTER_ENV: 'c'}))


class TestWake(unittest.TestCase):
    def test_sets_one_task(self):
        ecs = FakeEcs()
        self.assertTrue(scale.wake(ecs, TARGET))
        self.assertEqual(ecs.desired, 1)

    def test_no_target_does_nothing(self):
        self.assertFalse(scale.wake(FakeEcs(), None))

    def test_failure_does_not_raise(self):
        # The job is already queued; the alarm backstop starts the worker.
        self.assertFalse(scale.wake(FakeEcs(fail=True), TARGET))


class TestTrySleep(unittest.TestCase):
    def test_empty_queue_scales_to_zero(self):
        ecs = FakeEcs()
        self.assertTrue(scale.try_sleep(ecs, FakeSqs(), QURL, TARGET))
        self.assertEqual(ecs.calls, [0])

    def test_waiting_work_keeps_it_up(self):
        ecs = FakeEcs()
        self.assertFalse(scale.try_sleep(ecs, FakeSqs(depths=[1]), QURL, TARGET))
        self.assertEqual(ecs.calls, [])

    def test_job_queued_during_scale_down_wakes_it_again(self):
        # Empty at the first check, a job (and its wake) before the second.
        ecs = FakeEcs()
        self.assertFalse(scale.try_sleep(ecs, FakeSqs(depths=[0, 1]), QURL, TARGET))
        self.assertEqual(ecs.calls, [0, 1])

    def test_scale_failure_stays_up(self):
        self.assertFalse(scale.try_sleep(FakeEcs(fail=True), FakeSqs(), QURL, TARGET))

    def test_no_target_never_sleeps(self):
        self.assertFalse(scale.try_sleep(FakeEcs(), FakeSqs(), QURL, None))


class Clock:
    def __init__(self, step):
        self.now, self.step = 0.0, step

    def __call__(self):
        self.now += self.step
        return self.now


class TestServeIdleExit(unittest.TestCase):
    def serve(self, sqs, ecs, target=TARGET, step=consumer.IDLE_SECONDS / 2, runners=None):
        consumer.serve(QURL, target=target, ecs=ecs, clock=Clock(step),
                       clients=(FakeS3(), sqs, 'privb'), runners=runners or {})

    def test_exits_after_idle_and_scales_to_zero(self):
        ecs = FakeEcs()
        self.serve(FakeSqs(), ecs)
        self.assertEqual(ecs.calls, [0])

    def test_runs_waiting_job_before_sleeping(self):
        s3, sqs, ecs, ran = FakeS3(), FakeSqs(), FakeEcs(), []
        job = jobs.new_job('kennedy', 'materialize', asset='runbook')
        jobs.submit(s3, sqs, 'privb', {'box': QURL}, job, 'box')
        consumer.serve(QURL, target=TARGET, ecs=ecs, clock=Clock(consumer.IDLE_SECONDS / 2),
                       clients=(s3, sqs, 'privb'),
                       runners={'materialize': lambda job, report: ran.append(job['id'])})
        self.assertEqual(ran, [job['id']])
        self.assertEqual(ecs.calls, [0])
        self.assertEqual(sqs.queue, [])

    def test_box_without_target_stops_only_on_signal(self):
        import threading
        stop = threading.Event()
        calls = []

        class StoppingSqs(FakeSqs):
            def receive_message(self, **kw):
                calls.append(1)
                if len(calls) >= 5:
                    stop.set()
                return {}

        ecs = FakeEcs()
        consumer.serve(QURL, stop=stop, target=None, ecs=ecs, clock=Clock(consumer.IDLE_SECONDS),
                       clients=(FakeS3(), StoppingSqs(), 'privb'), runners={})
        self.assertEqual(len(calls), 5)
        self.assertEqual(ecs.calls, [])


if __name__ == '__main__':
    unittest.main()
