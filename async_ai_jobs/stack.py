from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_apigateway as apigw
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as _lambda
from aws_cdk import aws_lambda_event_sources as event_sources
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_sqs as sqs
from constructs import Construct


class AsyncAiJobsStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        jobs_table = dynamodb.Table(
            self,
            "AiJobsTable",
            partition_key=dynamodb.Attribute(
                name="jobId",
                type=dynamodb.AttributeType.STRING,
            ),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="expiresAt",
        )

        results_bucket = s3.Bucket(
            self,
            "AiJobResultsBucket",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )

        dead_letter_queue = sqs.Queue(
            self,
            "AiJobsDeadLetterQueue",
            retention_period=Duration.days(14),
        )

        jobs_queue = sqs.Queue(
            self,
            "AiJobsQueue",
            visibility_timeout=Duration.minutes(5),
            retention_period=Duration.days(4),
            dead_letter_queue=sqs.DeadLetterQueue(
                queue=dead_letter_queue,
                max_receive_count=3,
            ),
        )

        submit_job_fn = _lambda.Function(
            self,
            "SubmitAiJobFn",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="index.handler",
            timeout=Duration.seconds(10),
            code=_lambda.Code.from_asset(
                "stacks/ai/async_ai_jobs/lambda/submit_job"
            ),
            environment={
                "JOBS_TABLE_NAME": jobs_table.table_name,
                "JOBS_QUEUE_URL": jobs_queue.queue_url,
            },
        )

        process_job_fn = _lambda.Function(
            self,
            "ProcessAiJobFn",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="index.handler",
            timeout=Duration.minutes(2),
            code=_lambda.Code.from_asset(
                "stacks/ai/async_ai_jobs/lambda/process_job"
            ),
            environment={
                "JOBS_TABLE_NAME": jobs_table.table_name,
                "RESULTS_BUCKET_NAME": results_bucket.bucket_name,
                "BEDROCK_MODEL_ID": "anthropic.claude-3-haiku-20240307-v1:0",
            },
        )

        get_job_fn = _lambda.Function(
            self,
            "GetAiJobFn",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="index.handler",
            timeout=Duration.seconds(10),
            code=_lambda.Code.from_asset("stacks/ai/async_ai_jobs/lambda/get_job"),
            environment={
                "JOBS_TABLE_NAME": jobs_table.table_name,
                "RESULTS_BUCKET_NAME": results_bucket.bucket_name,
            },
        )

        jobs_table.grant_read_write_data(submit_job_fn)
        jobs_queue.grant_send_messages(submit_job_fn)
        jobs_table.grant_read_write_data(process_job_fn)
        results_bucket.grant_put(process_job_fn)
        jobs_table.grant_read_data(get_job_fn)
        results_bucket.grant_read(get_job_fn)
        process_job_fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["bedrock:InvokeModel"],
                resources=["*"],
            )
        )

        process_job_fn.add_event_source(
            event_sources.SqsEventSource(
                jobs_queue,
                batch_size=1,
                max_concurrency=3,
                report_batch_item_failures=True,
            )
        )

        api = apigw.RestApi(
            self,
            "AsyncAiJobsApi",
            rest_api_name="AsyncAiJobsApi",
            deploy_options=apigw.StageOptions(stage_name="prod"),
        )

        jobs_resource = api.root.add_resource("ai").add_resource("jobs")
        jobs_resource.add_method(
            "POST",
            apigw.LambdaIntegration(submit_job_fn),
        )
        job_resource = jobs_resource.add_resource("{jobId}")
        job_resource.add_method(
            "GET",
            apigw.LambdaIntegration(get_job_fn),
        )

        CfnOutput(self, "ApiUrl", value=api.url)
        CfnOutput(self, "JobsTableName", value=jobs_table.table_name)
        CfnOutput(self, "ResultsBucketName", value=results_bucket.bucket_name)
        CfnOutput(self, "JobsQueueUrl", value=jobs_queue.queue_url)
        CfnOutput(self, "DeadLetterQueueUrl", value=dead_letter_queue.queue_url)
