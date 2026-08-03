"""
Connects to the AgentCore Gateway and exposes its tools (backed by our
tools_lambda function) as LangChain BaseTool objects the graph can bind.

Three things worth flagging up front, because each one cost real debugging
time while building this:

1. Pinned mcp<2.0.0. As of this writing, mcp shipped a 2.0.0 major release
   that renames internal modules langchain-mcp-adapters (0.3.1) still imports
   directly - `from mcp.shared.context import RequestContext` breaks on 2.0.0.
   langchain-mcp-adapters declares "mcp>=1.24.0" with no upper bound, so pip
   will happily hand you the broken combination. requirements.txt pins
   mcp==1.29.0 to avoid this. Check whether that's still necessary before you
   assume it's fixed - it's the kind of thing that gets patched quietly.

2. Cognito access tokens (the ones you get from a client_credentials grant)
   do not carry an `aud` claim - only ID tokens do, and there's no ID token in
   a machine-to-machine flow. If you wire the Gateway's JWT authorizer to
   check `allowed_audience` against a Cognito access token you will get
   confusing 403s. Use `allowed_clients` (checked against the token's
   `client_id` claim) instead - see infra/gateway.tf.

3. The Cognito client secret is fetched from Secrets Manager here, lazily,
   on first use - not read from a plaintext env var, and not fetched at
   app.py's import time. See app.py's comment on COGNITO_CLIENT_SECRET_ARN
   for why import-time was the wrong place for it.
"""

from __future__ import annotations

import time
from typing import List

import boto3
import httpx
from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient

_token_cache: dict = {"access_token": None, "expires_at": 0}
_secret_cache: dict = {"value": None}


def _resolve_client_secret(client_secret_arn: str, region_name: str) -> str:
    if _secret_cache["value"] is None:
        secrets_client = boto3.client("secretsmanager", region_name=region_name)
        _secret_cache["value"] = secrets_client.get_secret_value(SecretId=client_secret_arn)["SecretString"]
    return _secret_cache["value"]


def _get_cognito_m2m_token(token_url: str, client_id: str, client_secret: str, scope: str) -> str:
    """Client-credentials grant against the Cognito token endpoint.

    Cached in-process for the token's lifetime minus a 60s safety margin.
    Runtime sessions are short-lived, but a session that makes several tool
    calls shouldn't re-authenticate on every single one.
    """
    now = time.time()
    if _token_cache["access_token"] and now < _token_cache["expires_at"]:
        return _token_cache["access_token"]

    response = httpx.post(
        token_url,
        data={"grant_type": "client_credentials", "scope": scope},
        auth=(client_id, client_secret),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=10.0,
    )
    response.raise_for_status()
    payload = response.json()

    _token_cache["access_token"] = payload["access_token"]
    _token_cache["expires_at"] = now + payload.get("expires_in", 3600) - 60
    return _token_cache["access_token"]


async def load_gateway_tools(
    gateway_url: str,
    token_url: str,
    client_id: str,
    client_secret_arn: str,
    scope: str,
    region_name: str,
) -> List[BaseTool]:
    """Fetch a fresh M2M token and return every tool the Gateway exposes.

    Tool names arrive prefixed with the gateway target's name, e.g.
    CloudwatchAlarms___check_cloudwatch_alarms - that's the Gateway's doing,
    not ours, and the Lambda side strips it back off (see
    tools_lambda/handler.py). We leave the prefix alone here since it's what
    the model actually sees and calls by.
    """
    client_secret = _resolve_client_secret(client_secret_arn, region_name)
    access_token = _get_cognito_m2m_token(token_url, client_id, client_secret, scope)

    client = MultiServerMCPClient(
        {
            "triagecore-gateway": {
                "transport": "streamable_http",
                "url": gateway_url,
                "headers": {"Authorization": f"Bearer {access_token}"},
            }
        }
    )
    return await client.get_tools()
