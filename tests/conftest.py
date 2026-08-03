"""
Lambda always has AWS_REGION set by the execution environment, so
tools_lambda/handler.py builds its boto3 clients at module scope (reused
across warm invocations - constructing a fresh client per call is a real,
measurable cold-start cost at scale). Locally / in CI there's no Lambda
runtime to set that variable, so we set a harmless default before anything
imports boto3.
"""

import os

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
