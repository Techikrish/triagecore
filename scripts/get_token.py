#!/usr/bin/env python3
"""
Fetch a Cognito client_credentials access token and print it - useful for
manually testing the Gateway's MCP endpoint directly with curl, independent
of the agent:

    TOKEN=$(python scripts/get_token.py)
    curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
      -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' \
      "$(terraform -chdir=infra output -raw gateway_url)"

Reads connection details from Terraform outputs so there's nothing to
hand-copy. Needs the client secret, which only exists in Secrets Manager
(see infra/secrets.tf) - this script resolves it via boto3, so it needs the
same AWS credentials terraform apply used.
"""

import json
import subprocess
import sys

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


def main() -> None:
    token_url = tf_output("cognito_token_url")
    client_id = tf_output("cognito_client_id")
    secret_arn = tf_output("cognito_client_secret_arn")
    scope = tf_output("gateway_scope")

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

    print(response.json()["access_token"])


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        print(f"terraform output failed - have you run `terraform apply` in infra/? ({exc})", file=sys.stderr)
        sys.exit(1)
