import json
import os
import importlib

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("JOBS_TABLE_NAME", "test-table")
os.environ.setdefault("JOBS_QUEUE_URL", "https://sqs.test/queue")
submit_index = importlib.import_module("async_ai_jobs.lambda.submit_job.index")


class DummyTable:
    def __init__(self):
        self.put_item_calls = []

    def put_item(self, **kwargs):
        self.put_item_calls.append(kwargs)


class DummySqs:
    def __init__(self):
        self.send_message_calls = []

    def send_message(self, **kwargs):
        self.send_message_calls.append(kwargs)


def test_handler_returns_202_and_queues_job(monkeypatch):
    dummy_table = DummyTable()
    dummy_sqs = DummySqs()
    monkeypatch.setattr(submit_index, "jobs_table", dummy_table)
    monkeypatch.setattr(submit_index, "sqs", dummy_sqs)
    monkeypatch.setattr(submit_index.uuid, "uuid4", lambda: "test-id")

    event = {"body": json.dumps({"prompt": "hello"})}
    response = submit_index.handler(event, None)

    assert response["statusCode"] == 202
    body = json.loads(response["body"])
    assert body["jobId"] == "test-id"
    assert body["status"] == "QUEUED"
    assert dummy_table.put_item_calls
    assert dummy_sqs.send_message_calls


def test_handler_rejects_invalid_json():
    response = submit_index.handler({"body": "not-json"}, None)

    assert response["statusCode"] == 400
    assert "Invalid JSON body" in json.loads(response["body"])["error"]


def test_handler_requires_prompt():
    response = submit_index.handler({"body": json.dumps({})}, None)

    assert response["statusCode"] == 400
    assert "Missing required field: prompt" in json.loads(response["body"])["error"]
