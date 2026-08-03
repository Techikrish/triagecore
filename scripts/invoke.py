#!/usr/bin/env python3
"""
Invoke the deployed TriageCore Runtime.

This does NOT use boto3's invoke_agent_runtime. AWS's own docs are explicit
about this: "If you're integrating your agent with OAuth, you can't use the
Amazon Web Services SDK to call InvokeAgentRuntime. Instead, make a HTTPS
request." Our Runtime is configured with a custom_jwt_authorizer (see
infra/runtime.tf) - Cognito, OAuth-shaped - not the default IAM/SigV4 auth
boto3 expects, so the SDK path would sign the request the wrong way and the
Runtime would reject it. This makes a plain HTTPS call with a Bearer token
instead, hitting the same InvokeAgentRuntime REST contract by hand.

Usage:
    python scripts/invoke.py "are there any active alarms right now?"
    python scripts/invoke.py "any alarms?" --session my-session-1
"""

import argparse
import json
import subprocess
import sys
from urllib.parse import quote

import boto3
import httpx


def tf_output(name: str) -> str:
    result = subprocess.run(
        ["terraform", "-chdir=infra", "output", "-raw", name],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def get_bearer_token(token_url: str, client_id: str, secret_arn: str, scope: str) -> str:
    secrets_client = boto3.client("secretsmanager")
    client_secret = secrets_client.get_secret_value(SecretId=secret_arn)["SecretString"]

    response = httpx.post(
        token_url,
        data={"grant_type": "client_credentials", "scope": scope},
        auth=(client_id, client_secret),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=10.0,
    )
    response.raise_for_status()
    return response.json()["access_token"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("prompt")
    parser.add_argument("--session", default="cli-session-1", help="runtime session id, for multi-turn continuity")
    parser.add_argument("--actor", default="oncall-default")
    args = parser.parse_args()

    region = tf_output("aws_region")
    runtime_arn = tf_output("agent_runtime_arn")
    token_url = tf_output("cognito_token_url")
    client_id = tf_output("cognito_client_id")
    secret_arn = tf_output("cognito_client_secret_arn")
    scope = tf_output("gateway_scope")

    token = get_bearer_token(token_url, client_id, secret_arn, scope)

    # The ARN goes in the URL path and contains ':' and '/' - both need
    # percent-encoding or the request 404s against the wrong route.
    encoded_arn = quote(runtime_arn, safe="")
    url = f"https://bedrock-agentcore.{region}.amazonaws.com/runtimes/{encoded_arn}/invocations"

    response = httpx.post(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": args.session,
        },
        json={"prompt": args.prompt, "actor_id": args.actor},
        timeout=60.0,
    )

    if response.status_code >= 400:
        print(f"HTTP {response.status_code}: {response.text}", file=sys.stderr)
        sys.exit(1)

    print(json.dumps(response.json(), indent=2))


if __name__ == "__main__":
    main()
