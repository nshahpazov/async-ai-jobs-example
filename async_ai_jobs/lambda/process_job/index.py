import json
import os
import time

import boto3

dynamodb = boto3.resource("dynamodb")
s3 = boto3.client("s3")
bedrock = boto3.client("bedrock-runtime")

jobs_table = dynamodb.Table(os.environ["JOBS_TABLE_NAME"])
results_bucket_name = os.environ["RESULTS_BUCKET_NAME"]
bedrock_model_id = os.environ["BEDROCK_MODEL_ID"]

DOMAIN_PROFILES = {
    "customer_support": {
        "role": "You are a senior customer support operations analyst.",
        "focus": "customer pain points, urgency, root causes, and follow-up actions",
    },
    "sales_operations": {
        "role": "You are a sales operations analyst reviewing customer account notes.",
        "focus": "buying signals, objections, renewal risk, and next best actions",
    },
    "hr_operations": {
        "role": "You are an HR operations analyst reviewing employee feedback.",
        "focus": "recurring themes, sentiment, urgency, and recommended follow-up",
    },
}


def normalize_text(value):
    return " ".join(str(value or "").split())


def preprocess_request(raw_job):
    domain = normalize_text(raw_job.get("domain")) or "customer_support"
    task = normalize_text(raw_job.get("task")) or "summarize_and_extract_actions"
    profile = DOMAIN_PROFILES.get(domain, DOMAIN_PROFILES["customer_support"])

    return {
        "domain": domain,
        "task": task,
        "prompt": normalize_text(raw_job.get("prompt")),
        "context": raw_job.get("context") or {},
        "system_prompt": profile["role"],
        "focus": profile["focus"],
    }


def build_structured_prompt(job):
    context_json = json.dumps(job["context"], sort_keys=True)
    return f"""
Domain: {job["domain"]}
Task: {job["task"]}
Focus areas: {job["focus"]}

Business context:
{context_json}

Raw business input:
{job["prompt"]}

Analyze the input for an operations team. Return only valid JSON with this shape:
{{
  "summary": "short executive summary",
  "themes": ["theme 1", "theme 2"],
  "urgent_items": ["urgent item 1", "urgent item 2"],
  "recommended_actions": ["action 1", "action 2"],
  "risks": ["risk 1", "risk 2"],
  "confidence": "low | medium | high"
}}
""".strip()


def extract_text(payload):
    text_parts = []
    for block in payload.get("content", []):
        if block.get("type") == "text":
            text_parts.append(block.get("text", ""))
    return "\n".join(text_parts).strip()


def invoke_bedrock(job):
    structured_prompt = build_structured_prompt(job)
    body = {
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": 800,
        "temperature": 0.2,
        "system": job["system_prompt"],
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": structured_prompt,
                    }
                ],
            }
        ],
    }

    response = bedrock.invoke_model(
        modelId=bedrock_model_id,
        contentType="application/json",
        accept="application/json",
        body=json.dumps(body),
    )
    payload = json.loads(response["body"].read())

    return {
        "model": bedrock_model_id,
        "domain": job["domain"],
        "task": job["task"],
        "structuredPrompt": structured_prompt,
        "text": extract_text(payload),
        "usage": payload.get("usage", {}),
    }


def parse_model_json(text):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def summarize_result(result):
    parsed = parse_model_json(result["text"])
    if isinstance(parsed, dict) and parsed.get("summary"):
        return str(parsed["summary"])[:500]
    return result["text"][:500]


def store_result_document(job_id, source_message, prepared_job, result):
    generated_at = int(time.time())
    key = f"ai-jobs/{job_id}/result.json"
    result_document = {
        "jobId": job_id,
        "generatedAt": generated_at,
        "request": {
            "domain": prepared_job["domain"],
            "task": prepared_job["task"],
            "context": prepared_job["context"],
            "prompt": source_message.get("prompt"),
        },
        "result": result,
    }

    s3.put_object(
        Bucket=results_bucket_name,
        Key=key,
        Body=json.dumps(result_document).encode("utf-8"),
        ContentType="application/json",
    )

    return {
        "bucket": results_bucket_name,
        "key": key,
        "summary": summarize_result(result),
        "generatedAt": generated_at,
    }


def process_record(record):
    body = json.loads(record["body"])
    job_id = body["jobId"]
    prepared_job = preprocess_request(body)
    now = int(time.time())

    jobs_table.update_item(
        Key={"jobId": job_id},
        UpdateExpression="SET #status = :status, updatedAt = :updatedAt",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={
            ":status": "PROCESSING",
            ":updatedAt": now,
        },
    )

    try:
        result = invoke_bedrock(prepared_job)
        result_document = store_result_document(job_id, body, prepared_job, result)
        jobs_table.update_item(
            Key={"jobId": job_id},
            UpdateExpression=(
                "SET #status = :status, "
                "resultS3Bucket = :resultS3Bucket, "
                "resultS3Key = :resultS3Key, "
                "resultSummary = :resultSummary, "
                "#model = :model, "
                "completedAt = :completedAt, "
                "updatedAt = :updatedAt"
            ),
            ExpressionAttributeNames={
                "#status": "status",
                "#model": "model",
            },
            ExpressionAttributeValues={
                ":status": "SUCCEEDED",
                ":resultS3Bucket": result_document["bucket"],
                ":resultS3Key": result_document["key"],
                ":resultSummary": result_document["summary"],
                ":model": result["model"],
                ":completedAt": result_document["generatedAt"],
                ":updatedAt": int(time.time()),
            },
        )
    except Exception as exc:
        jobs_table.update_item(
            Key={"jobId": job_id},
            UpdateExpression="SET #status = :status, #error = :error, updatedAt = :updatedAt",
            ExpressionAttributeNames={
                "#status": "status",
                "#error": "error",
            },
            ExpressionAttributeValues={
                ":status": "FAILED",
                ":error": str(exc),
                ":updatedAt": int(time.time()),
            },
        )
        raise


def handler(event, context):
    print("ProcessAiJobFn event:", json.dumps(event))
    failures = []

    for record in event["Records"]:
        try:
            process_record(record)
        except Exception:
            failures.append({"itemIdentifier": record["messageId"]})

    return {"batchItemFailures": failures}
