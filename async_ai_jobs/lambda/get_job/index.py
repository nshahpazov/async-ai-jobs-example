import json
import os
from decimal import Decimal

import boto3

dynamodb = boto3.resource("dynamodb")
s3 = boto3.client("s3")

jobs_table = dynamodb.Table(os.environ["JOBS_TABLE_NAME"])
results_bucket_name = os.environ["RESULTS_BUCKET_NAME"]


def to_json_safe(value):
    if isinstance(value, list):
        return [to_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {key: to_json_safe(item) for key, item in value.items()}
    if isinstance(value, Decimal):
        return int(value) if value % 1 == 0 else float(value)
    return value


def response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(to_json_safe(body)),
    }


def load_result_document(item):
    key = item.get("resultS3Key")
    if not key:
        return None

    bucket = item.get("resultS3Bucket", results_bucket_name)
    result = s3.get_object(Bucket=bucket, Key=key)
    return json.loads(result["Body"].read().decode("utf-8"))


def handler(event, context):
    print("GetAiJobFn event:", json.dumps(event))
    job_id = event.get("pathParameters", {}).get("jobId")

    if not job_id:
        return response(400, {"error": "Missing path parameter: jobId"})

    result = jobs_table.get_item(Key={"jobId": job_id})
    item = result.get("Item")

    if not item:
        return response(404, {"error": "Job not found", "jobId": job_id})

    if item.get("status") == "SUCCEEDED":
        result_document = load_result_document(item)
        if result_document:
            item["result"] = result_document["result"]

    return response(200, item)
