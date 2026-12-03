"""
CDK stack for the email photo inlet pipeline.

Resources:
  - S3 ingress bucket (SES delivers raw emails here)
  - Lambda function (triggered by S3, POSTs to webapp)
  - IAM role for Lambda
  - SES receipt rule set + receipt rule
"""
import os
from aws_cdk import (
    Stack,
    Duration,
    RemovalPolicy,
    BundlingOptions,
    aws_s3 as s3,
    aws_lambda as lambda_,
    aws_s3_notifications as s3n,
    aws_iam as iam,
    aws_ses as ses,
    aws_ses_actions as ses_actions,
    aws_secretsmanager as secretsmanager,
)
from constructs import Construct


class EmailPhotoStack(Stack):

    def __init__(self, scope: Construct, construct_id: str,
                 webapp_url: str,
                 receipt_addresses: list[str],
                 service_token_secret: str = "",
                 image_by_reference: bool = False,
                 **kwargs):
        super().__init__(scope, construct_id, **kwargs)

        # --- IAM role for EC2 webapp server ---
        # Attach to the SCVFD EC2 instance so the webapp can write images to S3
        # without credentials on disk.
        ec2_role = iam.Role(
            self, "AtlasWebappEC2Role",
            role_name="atlas-webapp-ec2-role",
            assumed_by=iam.ServicePrincipal("ec2.amazonaws.com"),
        )

        ec2_instance_profile = iam.CfnInstanceProfile(
            self, "AtlasWebappInstanceProfile",
            instance_profile_name="atlas-webapp-instance-profile",
            roles=[ec2_role.role_name],
        )

        # --- S3 data bucket (stores processed images permanently) ---
        data_bucket = s3.Bucket(
            self, "AtlasDataBucket",
            bucket_name="scs-atlas-data",
            removal_policy=RemovalPolicy.RETAIN,
            block_public_access=s3.BlockPublicAccess(
                block_public_acls=True,
                ignore_public_acls=True,
                block_public_policy=False,
                restrict_public_buckets=False,
            ),
        )

        # Public read for email photos only — rest of bucket stays private
        data_bucket.add_to_resource_policy(
            iam.PolicyStatement(
                principals=[iam.AnyPrincipal()],
                actions=["s3:GetObject"],
                resources=[data_bucket.arn_for_objects("*/media/email_photos/*")],
            )
        )

        # Grant EC2 webapp role write access to image storage
        data_bucket.grant_put(ec2_role)

        # Grant EC2 webapp role read access to CloudWatch Logs (for /log endpoint)
        ec2_role.add_to_policy(iam.PolicyStatement(
            actions=["logs:DescribeLogStreams", "logs:GetLogEvents"],
            resources=[f"arn:aws:logs:*:*:log-group:/aws/lambda/atlas-email-photo-handler:*"],
        ))

        # Grant EC2 webapp role permission to send bounce emails via SES
        # and to update the receipt rule when new atlases are created
        ec2_role.add_to_policy(iam.PolicyStatement(
            actions=["ses:SendEmail", "ses:SendRawEmail",
                     "ses:DescribeReceiptRuleSet", "ses:UpdateReceiptRule"],
            resources=["*"],
        ))

        # --- S3 ingress bucket ---
        ingress_bucket = s3.Bucket(
            self, "AtlasIngressBucket",
            bucket_name="atlas-ingress",
            versioned=True,
            removal_policy=RemovalPolicy.RETAIN,  # don't delete emails on stack destroy
            lifecycle_rules=[
                s3.LifecycleRule(
                    # Auto-delete raw emails after 30 days (processed ones deleted by Lambda)
                    expiration=Duration.days(30),
                    # Expire noncurrent versions after 30 days so deleted objects don't accumulate
                    noncurrent_version_expiration=Duration.days(30),
                )
            ],
        )

        # --- Lambda IAM role ---
        lambda_role = iam.Role(
            self, "EmailPhotoLambdaRole",
            assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
            managed_policies=[
                iam.ManagedPolicy.from_aws_managed_policy_name(
                    "service-role/AWSLambdaBasicExecutionRole"
                )
            ],
        )

        # Read + delete from ingress bucket; write needed to move emails to no-gps/ subdir
        ingress_bucket.grant_read(lambda_role)
        ingress_bucket.grant_delete(lambda_role)
        ingress_bucket.grant_put(lambda_role)

        # --- Lambda function ---
        email_lambda = lambda_.Function(
            self, "EmailPhotoHandler",
            function_name="atlas-email-photo-handler",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="email_photo_handler.handler",
            code=lambda_.Code.from_asset(
                os.path.join(os.path.dirname(__file__), "..", "lambda_build")
            ),
            role=lambda_role,
            # Longer than the API's 60 s (atlas_cloud_stack.API_TIMEOUT), so the
            # API's answer, or CloudFront's 504, always arrives first.
            timeout=Duration.minutes(3),
            memory_size=512,
            environment={
                "WEBAPP_URL": webapp_url,
                # Read by the handler at runtime, so the token is never in the
                # function's configuration.
                "SERVICE_TOKEN_SECRET": service_token_secret,
                # Off until cutover: the box's code reads only inline images.
                "IMAGE_BY_REFERENCE": "1" if image_by_reference else "0",
            },
        )
        if service_token_secret:
            secretsmanager.Secret.from_secret_name_v2(
                self, "ServiceTokenSecret", service_token_secret).grant_read(email_lambda)

        # Allow SES to invoke the Lambda (needed if using Lambda action directly;
        # with S3 trigger this is handled by S3 notification permissions)
        email_lambda.add_permission(
            "AllowS3Invoke",
            principal=iam.ServicePrincipal("s3.amazonaws.com"),
            source_arn=ingress_bucket.bucket_arn,
        )

        # S3 → Lambda trigger
        ingress_bucket.add_event_notification(
            s3.EventType.OBJECT_CREATED,
            s3n.LambdaDestination(email_lambda),
            s3.NotificationKeyFilter(prefix="incoming/"),
        )

        # --- SES: allow SES to write to the ingress bucket ---
        ingress_bucket.add_to_resource_policy(
            iam.PolicyStatement(
                principals=[iam.ServicePrincipal("ses.amazonaws.com")],
                actions=["s3:PutObject"],
                resources=[ingress_bucket.arn_for_objects("*")],
                conditions={
                    "StringEquals": {
                        "aws:Referer": self.account,
                    }
                },
            )
        )

        # --- SES receipt rule set ---
        rule_set = ses.ReceiptRuleSet(
            self, "AtlasReceiptRuleSet",
            receipt_rule_set_name="atlas-email-inlet",
        )

        rule_set.add_rule(
            "DeliverToS3",
            recipients=receipt_addresses,
            actions=[
                ses_actions.S3(
                    bucket=ingress_bucket,
                    object_key_prefix="incoming/",
                )
            ],
            scan_enabled=True,
            tls_policy=ses.TlsPolicy.REQUIRE,
        )
