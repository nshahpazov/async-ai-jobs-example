#!/usr/bin/env python3

from aws_cdk import App
from async_ai_jobs.stack import AsyncAiJobsStack

app = App()
AsyncAiJobsStack(app, "AsyncAiJobsStack")
app.synth()
