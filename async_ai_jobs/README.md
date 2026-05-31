# Async Customer Support Analysis Stack

This stack demonstrates a production-friendly pattern for customer support analysis workloads that should not run inside a single HTTP request.

Instead of making the client wait for model processing, the API accepts a ticket analysis job, queues the work, processes it asynchronously, stores state in DynamoDB, and stores the full result in S3.

## Architecture

```text
Client
  -> API Gateway POST /ai/jobs
  -> SubmitAiJobFn
  -> DynamoDB job status = QUEUED
  -> SQS jobs queue
  -> ProcessAiJobFn
  -> normalize and structure support input
  -> Amazon Bedrock
  -> S3 result
  -> DynamoDB job status = SUCCEEDED / FAILED

Client
  -> API Gateway GET /ai/jobs/{jobId}
  -> GetAiJobFn
  -> DynamoDB job status
  -> S3 result if the job succeeded
```

## Core Idea

Ticket analysis tasks can be slow, bursty, and more expensive than normal request handling. A queue-based design turns them into controlled background jobs:

- The API responds quickly with `202 Accepted`.
- SQS buffers spikes.
- Lambda worker concurrency limits protect downstream AI providers.
- The worker performs domain-aware prompt preprocessing before calling Bedrock.
- DynamoDB stores job state and result pointers.
- S3 stores the full prompt and model output.
- A DLQ captures jobs that repeatedly fail.

## Storage Model

```text
DynamoDB
  jobId
  status
  domain
  task
  createdAt / updatedAt
  model
  resultSummary
  resultS3Key
  error

S3
  full request context
  preprocessed prompt
  Bedrock output
  token usage metadata
```

This keeps the fast job lookup small while allowing model outputs to grow beyond DynamoDB's item-size limits.

## Bedrock Model

The worker uses Amazon Bedrock Runtime with this default model:

```text
anthropic.claude-3-haiku-20240307-v1:0
```

You can change it in `stack.py` by updating `BEDROCK_MODEL_ID`.

Before deploying, make sure this model is enabled in your AWS account and available in your target region.

## Deploy

Uncomment the stack in `app.py`:

```python
from stacks.ai.async_ai_jobs.stack import AsyncAiJobsStack

AsyncAiJobsStack(app, "AsyncAiJobsStack")
```

Then deploy:

```bash
uv run cdk deploy AsyncAiJobsStack
```

## Submit a Job

```bash
API_URL="https://xxxxxxxxxx.execute-api.REGION.amazonaws.com/prod"

curl -X POST "${API_URL}/ai/jobs" \
  -H "Content-Type: application/json" \
  -d '{
    "domain": "customer_support",
    "task": "summarize_and_extract_actions",
    "context": {
      "product": "Acme Helpdesk",
      "audience": "customer support leadership"
    },
    "prompt": "Ticket 1: Customers report delayed password reset emails. Ticket 2: Several enterprise users cannot export invoices. Ticket 3: A customer says the mobile app crashes after login."
  }'
```

Example response:

```json
{
  "jobId": "d4e6e9b8-...",
  "status": "QUEUED",
  "statusUrl": "/ai/jobs/d4e6e9b8-..."
}
```

## Check the Result

Poll the job endpoint with the returned `jobId`:

```bash
curl "${API_URL}/ai/jobs/<JOB_ID>"
```

You can also inspect the table directly:

```bash
aws dynamodb get-item \
  --table-name "<JOBS_TABLE_NAME>" \
  --key '{"jobId":{"S":"<JOB_ID>"}}'
```

The full result is stored in S3 under the `resultS3Key` recorded in DynamoDB.

## Why This Is Useful For AI Systems

This pattern is a good fit for:

- summarizing support tickets
- extracting urgent customer issues
- grouping tickets by theme
- routing follow-up actions to support teams
- creating daily or hourly support operations summaries
- any model call that may exceed normal API timeout expectations

The worker shows a real Bedrock call and a small preprocessing layer:

```text
raw request
  -> normalize fields
  -> select a business profile
  -> build a structured prompt
  -> call Bedrock
  -> store full output in S3
  -> update DynamoDB with status and result pointer
```
