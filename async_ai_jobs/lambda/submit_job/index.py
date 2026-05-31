import json
import os
import time
import uuid

import boto3

dynamodb = boto3.resource("dynamodb")
sqs = boto3.client("sqs")

jobs_table = dynamodb.Table(os.environ["JOBS_TABLE_NAME"])
jobs_queue_url = os.environ["JOBS_QUEUE_URL"]


def response(status_code, body):
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def handler(event, context):
    print("SubmitAiJobFn event:", json.dumps(event))

    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return response(400, {"error": "Invalid JSON body"})

    prompt = body.get("prompt")
    if not prompt:
        return response(400, {"error": "Missing required field: prompt"})

    domain = body.get("domain", "customer_support")
    task = body.get("task", "summarize_and_extract_actions")
    context = body.get("context", {})
    job_id = body.get("jobId") or str(uuid.uuid4())
    now = int(time.time())
    expires_at = now + 7 * 24 * 60 * 60

    job = {
        "jobId": job_id,
        "status": "QUEUED",
        "domain": domain,
        "task": task,
        "prompt": prompt,
        "context": context,
        "createdAt": now,
        "updatedAt": now,
        "expiresAt": expires_at,
    }

    jobs_table.put_item(
        Item=job,
        ConditionExpression="attribute_not_exists(jobId)",
    )

    sqs.send_message(
        QueueUrl=jobs_queue_url,
        MessageBody=json.dumps(
            {
                "jobId": job_id,
                "domain": domain,
                "task": task,
                "prompt": prompt,
                "context": context,
            }
        ),
    )

    return response(
        202,
        {
            "jobId": job_id,
            "status": "QUEUED",
            "statusUrl": f"/ai/jobs/{job_id}",
        },
    )
