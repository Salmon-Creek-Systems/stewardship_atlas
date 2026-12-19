"""The render worker on ECS Fargate (Phase 5b of documents/cloud_native_plan.md).

Replaces the box as the consumer of the render queue: every ``runs_on: box``
job (QGIS, Chromium, the GDAL/rasterio inlets, create_atlas). The image is
infrastructure/worker/Dockerfile, built by CI.

Cost is the point: the service sits at zero tasks. Queueing a render job starts
it (the API calls ``ecs:UpdateService``; python/atlas_worker_scale.py), and the
worker scales itself back to zero after 10 idle minutes. An alarm on the
queue's visible messages also starts it, as a backstop for a lost start: slow,
because SQS metrics lag on a queue that has been idle for hours, but it means a
job is never stranded. There is deliberately no scale-in alarm: "no visible
messages" is also true while a job runs, and it would stop the task mid-render.

Networking: the default VPC's public subnets with a public IP and outbound
only. A NAT gateway (~$32/month) would cost more than the worker.

The same image runs the hourly usage report as a scheduled task, replacing the
box's cron.

The cluster and service have fixed names because the worker's own environment
names its service (to scale it to zero), and a generated name would make the
task definition depend on the service that depends on it.
"""
from aws_cdk import (
    Duration,
    RemovalPolicy,
    aws_applicationautoscaling as appscaling,
    aws_cloudwatch as cloudwatch,
    aws_cloudwatch_actions as cw_actions,
    aws_ec2 as ec2,
    aws_ecs as ecs,
    aws_events as events,
    aws_events_targets as targets,
    aws_iam as iam,
    aws_logs as logs,
)
from constructs import Construct

# Four times the box's memory: a runbook render or a terrain inlet must not be
# the thing that runs out. ~$0.23/hour, billed only while a task runs.
WORKER_CPU = 4096
WORKER_MEMORY_MIB = 16384
# Scratch for sessions: an atlas hydrates here (scvfd's staging is ~600 MB, and
# DEM and LANDFIRE inlets write rasters of several GB).
WORKER_SCRATCH_GIB = 100

USAGE_CPU = 512
USAGE_MEMORY_MIB = 1024


def cluster_name(env_name: str) -> str:
    return f"atlas-{env_name}"


def service_name(env_name: str) -> str:
    return f"atlas-worker-{env_name}"


def service_arn(stack, env_name: str) -> str:
    """Built from the fixed names, not a reference to the service: the API
    (whose function URL the distribution uses) and the task role (which the
    service depends on) both need it, and a reference makes either a cycle."""
    return (f"arn:aws:ecs:{stack.region}:{stack.account}:service/"
            f"{cluster_name(env_name)}/{service_name(env_name)}")


class RenderWorker(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, env_name: str, repo, image_tag: str,
                 render_queue, private_data, public_outlets, log_bucket, distribution,
                 app_secrets, public_base_url: str, photo_bucket: str,
                 member_routes=None, member_routes_access=None):
        super().__init__(scope, construct_id)
        stack = scope
        self._stack, self._env_name = stack, env_name

        vpc = ec2.Vpc.from_lookup(self, "DefaultVpc", is_default=True)
        self.cluster = ecs.Cluster(self, "Cluster", vpc=vpc, cluster_name=cluster_name(env_name))
        image = ecs.ContainerImage.from_ecr_repository(repo, tag=image_tag)
        log_group = logs.LogGroup(
            self, "Logs",
            retention=logs.RetentionDays.ONE_MONTH,
            removal_policy=RemovalPolicy.DESTROY,
        )
        public_subnets = ec2.SubnetSelection(subnet_type=ec2.SubnetType.PUBLIC)

        # --- The worker ------------------------------------------------------
        task = ecs.FargateTaskDefinition(
            self, "WorkerTask",
            cpu=WORKER_CPU,
            memory_limit_mib=WORKER_MEMORY_MIB,
            ephemeral_storage_gib=WORKER_SCRATCH_GIB,
        )
        task.add_container(
            "worker",
            image=image,
            logging=ecs.LogDrivers.aws_logs(stream_prefix="worker", log_group=log_group),
            # Fargate's maximum. A deploy mid-render cuts the job; SQS redelivers it.
            stop_timeout=Duration.seconds(120),
            environment={
                "ATLAS_ENV": env_name,
                "ATLAS_RENDER_QUEUE_URL": render_queue.queue_url,
                "ATLAS_JOBS_REGION": stack.region,
                "ATLAS_PRIVATE_BUCKET": private_data.bucket_name,
                "ATLAS_OUTLETS_BUCKET": public_outlets.bucket_name,
                "ATLAS_DISTRIBUTION_ID": distribution.distribution_id,
                "ATLAS_PUBLIC_BASE_URL": public_base_url,
                "ATLAS_WORKSPACE_ROOT": "/tmp/atlas_workspace",
                "SWALES_ROOT": "/tmp/atlas_workspace",
                "ATLAS_SHARED_DIR": "/tmp/atlas_shared",
                "ATLAS_DATA_BUCKET": photo_bucket,
                "DAGSTER_HOME": "/tmp/dagster_home",
                "ATLAS_GSPREAD_SECRET": app_secrets["gspread"],
                "ATLAS_ANTHROPIC_SECRET": app_secrets["anthropic"],
                "ATLAS_WORKER_CLUSTER": cluster_name(env_name),
                "ATLAS_WORKER_SERVICE": service_name(env_name),
                # Publish writes a version's member routes (python/member_routes.py).
                **({"ATLAS_KVS_ARN": member_routes.key_value_store_arn} if member_routes else {}),
            },
        )
        role = task.task_role
        if member_routes_access is not None:
            role.add_to_principal_policy(member_routes_access)
        # What the box's role and the jobs Lambda can do, for the same jobs.
        private_data.grant_read_write(role)
        private_data.grant_delete(role, objects_key_pattern="*/staging/*")
        private_data.grant_delete(role, objects_key_pattern="*/lock")
        public_outlets.grant_read_write(role)
        public_outlets.grant_delete(role)
        render_queue.grant_consume_messages(role)
        for secret in app_secrets["secrets"]:
            secret.grant_read(role)
        role.add_to_principal_policy(iam.PolicyStatement(
            actions=["cloudfront:CreateInvalidation"],
            resources=[f"arn:aws:cloudfront::{stack.account}:distribution/"
                       f"{distribution.distribution_id}"],
        ))
        # COG uploads (s3_upload outlets) and photos, as the box could.
        role.add_to_principal_policy(iam.PolicyStatement(
            actions=["s3:PutObject"],
            resources=[f"arn:aws:s3:::{photo_bucket}/*"],
        ))
        # create_atlas registers {slug}@fireatlas.org on the receipt rule (prod,
        # logged-in creator). SES receipt rules have no resource-level ARNs.
        role.add_to_principal_policy(iam.PolicyStatement(
            actions=["ses:DescribeReceiptRuleSet", "ses:UpdateReceiptRule",
                     "ses:SendEmail", "ses:SendRawEmail"],
            resources=["*"],
        ))

        # No desired_count: CloudFormation creates the service with one task
        # (which idles and scales itself to zero) and leaves the count alone on
        # every later deploy, so a deploy never stops a running job by setting 0.
        self.service = ecs.FargateService(
            self, "WorkerService",
            cluster=self.cluster,
            service_name=service_name(env_name),
            task_definition=task,
            assign_public_ip=True,
            vpc_subnets=public_subnets,
            min_healthy_percent=0,
            max_healthy_percent=100,
            circuit_breaker=ecs.DeploymentCircuitBreaker(rollback=True),
        )
        # The worker scales its own service to zero.
        role.add_to_principal_policy(iam.PolicyStatement(
            actions=["ecs:UpdateService"],
            resources=[service_arn(stack, env_name)],
        ))

        # Backstop: visible messages start the worker if nothing else did.
        scaling = self.service.auto_scale_task_count(min_capacity=0, max_capacity=1)
        start = appscaling.StepScalingAction(
            self, "BackstopStart",
            scaling_target=scaling,
            adjustment_type=appscaling.AdjustmentType.EXACT_CAPACITY,
            cooldown=Duration.minutes(5),
        )
        start.add_adjustment(adjustment=1, lower_bound=0)
        alarm = cloudwatch.Alarm(
            self, "QueueWaiting",
            alarm_description="Render jobs waiting: start the Fargate worker (backstop for a lost wake)",
            metric=render_queue.metric_approximate_number_of_messages_visible(
                period=Duration.minutes(1), statistic="Maximum"),
            threshold=1,
            comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
            evaluation_periods=2,
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )
        alarm.add_alarm_action(cw_actions.ApplicationScalingAction(start))

        # --- The usage report, hourly -----------------------------------------
        usage_task = ecs.FargateTaskDefinition(
            self, "UsageTask", cpu=USAGE_CPU, memory_limit_mib=USAGE_MEMORY_MIB)
        usage_task.add_container(
            "usage",
            image=image,
            command=["python", "scripts/usage_report.py", "--source", "cloudfront"],
            logging=ecs.LogDrivers.aws_logs(stream_prefix="usage", log_group=log_group),
            environment={
                "ATLAS_PRIVATE_BUCKET": private_data.bucket_name,
                "ATLAS_LOGS_BUCKET": log_bucket.bucket_name,
            },
        )
        log_bucket.grant_read(usage_task.task_role)
        private_data.grant_read_write(usage_task.task_role, "usage/*")
        events.Rule(
            self, "UsageHourly",
            description="Usage report from CloudFront's logs (scripts/usage_report.py)",
            schedule=events.Schedule.cron(minute="27"),
            targets=[targets.EcsTask(
                cluster=self.cluster,
                task_definition=usage_task,
                subnet_selection=public_subnets,
                assign_public_ip=True,
            )],
        )

    def allow_wake(self, fn):
        """Let ``fn`` (the API) start the worker, and tell it which service."""
        fn.add_environment("ATLAS_WORKER_CLUSTER", cluster_name(self._env_name))
        fn.add_environment("ATLAS_WORKER_SERVICE", service_name(self._env_name))
        fn.add_to_role_policy(iam.PolicyStatement(
            actions=["ecs:UpdateService"],
            resources=[service_arn(self._stack, self._env_name)],
        ))
