import json
import io
import os
import importlib

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("JOBS_TABLE_NAME", "test-table")
os.environ.setdefault("RESULTS_BUCKET_NAME", "test-bucket")
get_index = importlib.import_module("async_ai_jobs.lambda.get_job.index")


class DummyTable:
    def __init__(self, item=None):
        self.item = item or {}

    def get_item(self, **kwargs):
        return {"Item": self.item}


class DummyS3:
    def __init__(self, body_data):
        self.body = io.BytesIO(json.dumps(body_data).encode("utf-8"))

    def get_object(self, **kwargs):
        return {"Body": self.body}


def test_handler_returns_400_without_job_id():
    response = get_index.handler({"pathParameters": {}}, None)

    assert response["statusCode"] == 400
    assert json.loads(response["body"])["error"] == "Missing path parameter: jobId"


def test_handler_returns_404_when_job_missing(monkeypatch):
    dummy_table = DummyTable(item=None)
    monkeypatch.setattr(get_index, "jobs_table", dummy_table)

    response = get_index.handler({"pathParameters": {"jobId": "job-1"}}, None)

    assert response["statusCode"] == 404
    assert json.loads(response["body"])["jobId"] == "job-1"


def test_handler_includes_result_for_succeeded_job(monkeypatch):
    item = {
        "jobId": "job-1",
        "status": "SUCCEEDED",
        "resultS3Bucket": "bucket",
        "resultS3Key": "path/to/result.json",
    }
    dummy_table = DummyTable(item=item)
    dummy_s3 = DummyS3({"result": {"foo": "bar"}})
    monkeypatch.setattr(get_index, "jobs_table", dummy_table)
    monkeypatch.setattr(get_index, "s3", dummy_s3)

    response = get_index.handler({"pathParameters": {"jobId": "job-1"}}, None)

    assert response["statusCode"] == 200
    body = json.loads(response["body"])
    assert body["result"] == {"foo": "bar"}
