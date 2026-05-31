import json
import io
import os
import importlib

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ.setdefault("JOBS_TABLE_NAME", "test-table")
os.environ.setdefault("RESULTS_BUCKET_NAME", "test-bucket")
os.environ.setdefault("BEDROCK_MODEL_ID", "test-model")
process_index = importlib.import_module("async_ai_jobs.lambda.process_job.index")


class DummyJobsTable:
    def __init__(self):
        self.update_item_calls = []

    def update_item(self, **kwargs):
        self.update_item_calls.append(kwargs)


class DummyS3:
    def __init__(self):
        self.put_object_calls = []

    def put_object(self, **kwargs):
        self.put_object_calls.append(kwargs)


class DummyBedrock:
    def invoke_model(self, **kwargs):
        return {
            "body": io.BytesIO(json.dumps({
                "content": [{"type": "text", "text": "{\"summary\": \"done\"}"}],
                "usage": {"totalTokens": 1},
            }).encode("utf-8"))
        }


def test_preprocess_request_defaults_missing_fields():
    raw_job = {"prompt": "hello"}
    result = process_index.preprocess_request(raw_job)

    assert result["domain"] == "customer_support"
    assert result["task"] == "summarize_and_extract_actions"
    assert result["prompt"] == "hello"
    assert result["system_prompt"]
    assert result["focus"]


def test_build_structured_prompt_includes_context_and_prompt():
    job = {
        "domain": "customer_support",
        "task": "review",
        "focus": "focus",
        "context": {"key": "value"},
        "prompt": "hello",
    }
    prompt = process_index.build_structured_prompt(job)

    assert "Domain: customer_support" in prompt
    assert "Task: review" in prompt
    assert "Raw business input:" in prompt
    assert "hello" in prompt


def test_extract_text_ignores_nontext_blocks():
    payload = {
        "content": [
            {"type": "text", "text": "hello"},
            {"type": "image", "text": "ignored"},
        ]
    }
    assert process_index.extract_text(payload) == "hello"


def test_parse_model_json_returns_none_for_invalid_json():
    assert process_index.parse_model_json("not-json") is None


def test_store_result_document_puts_s3_object(monkeypatch):
    dummy_s3 = DummyS3()
    monkeypatch.setattr(process_index, "s3", dummy_s3)
    monkeypatch.setattr(process_index, "results_bucket_name", "test-bucket")

    result = {"model": "m", "text": "text", "usage": {}}
    document = process_index.store_result_document("job-1", {"prompt": "hello"}, {"domain": "customer_support", "task": "review", "context": {}}, result)

    assert dummy_s3.put_object_calls
    assert document["bucket"] == "test-bucket"
    assert document["key"].endswith("result.json")
    assert document["summary"] == "text"


def test_handler_returns_no_failures_on_success(monkeypatch):
    dummy_table = DummyJobsTable()
    monkeypatch.setattr(process_index, "jobs_table", dummy_table)
    monkeypatch.setattr(process_index, "s3", DummyS3())
    monkeypatch.setattr(process_index, "bedrock", DummyBedrock())

    def fake_store_result_document(job_id, source_message, prepared_job, result):
        return {"bucket": "test-bucket", "key": "test-key", "summary": "done", "generatedAt": 123}

    monkeypatch.setattr(process_index, "store_result_document", fake_store_result_document)

    record = {
        "messageId": "msg-1",
        "body": json.dumps({"jobId": "job-1", "prompt": "hello", "domain": "customer_support", "task": "review", "context": {}}),
    }
    result = process_index.handler({"Records": [record]}, None)

    assert result == {"batchItemFailures": []}
    assert len(dummy_table.update_item_calls) >= 1
