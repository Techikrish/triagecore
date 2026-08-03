"""
TriageCore - a read-only DevOps triage agent hosted on AgentCore Runtime.

Verified against bedrock_agentcore==1.19.0. The runtime contract is fixed by
the SDK, not by us: it serves POST /invocations, GET /ping, and a /ws route,
and app.run() starts that server on port 8080. We only fill in the
@app.entrypoint function.

Everything that varies between environments (which Gateway, which Memory
resource, which model) comes in through env vars set by Terraform - see
infra/runtime.tf's environment_variables block. Nothing here should need to
change between a dev deploy and a prod deploy.
"""

from __future__ import annotations

import logging
import os

from bedrock_agentcore import BedrockAgentCoreApp, RequestContext
from langchain_aws import ChatBedrockConverse
from langchain_core.messages import HumanMessage

from graph import build_graph
from mcp_tools import load_gateway_tools
from memory_store import AgentMemory

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("triagecore")

app = BedrockAgentCoreApp()

AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")

# Bedrock model IDs are not stable across time or region - what's current when
# you read this may not be current when you deploy. Confirm against
# `aws bedrock list-inference-profiles` or the console before trusting this
# default; treat it as a variable, not a constant.
MODEL_ID = os.environ.get(
    "BEDROCK_MODEL_ID", "global.anthropic.claude-sonnet-4-5-20250929-v1:0"
)

GATEWAY_URL = os.environ["GATEWAY_URL"]
COGNITO_TOKEN_URL = os.environ["COGNITO_TOKEN_URL"]
COGNITO_CLIENT_ID = os.environ["COGNITO_CLIENT_ID"]
# ARN, not the value - the value is a credential and lives in Secrets Manager
# (see infra/secrets.tf). mcp_tools.py resolves it lazily on first use and
# caches it in-process, the same way it caches the token that secret buys.
# Deliberately not fetched here at import time: this module needs to import
# and app.run() needs to be able to serve /ping cleanly even in an
# environment without live AWS access (e.g. a quick local sanity check) -
# only an actual /invocations call should require reaching AWS.
COGNITO_CLIENT_SECRET_ARN = os.environ["COGNITO_CLIENT_SECRET_ARN"]
GATEWAY_SCOPE = os.environ.get("GATEWAY_SCOPE", "triagecore-resource/invoke")
MEMORY_ID = os.environ["MEMORY_ID"]

_llm = ChatBedrockConverse(model=MODEL_ID, region_name=AWS_REGION, temperature=0)
_memory = AgentMemory(memory_id=MEMORY_ID, region_name=AWS_REGION)


@app.entrypoint
async def invoke(payload: dict, context: RequestContext) -> dict:
    """
    Expected payload shape: {"prompt": "...", "actor_id": "optional"}

    actor_id defaults to a fixed value because this demo assumes one shared
    on-call identity behind the Cognito M2M client, not per-human accounts.
    If you're fronting this with real end users, derive actor_id from the
    caller's validated identity (a claim off the inbound JWT) instead of
    trusting a client-supplied field - a caller could otherwise read another
    actor's session history just by naming it.
    """
    prompt = payload.get("prompt")
    if not prompt:
        return {"error": "payload must include a 'prompt' field"}

    actor_id = payload.get("actor_id", "oncall-default")
    session_id = context.session_id or "no-session"

    logger.info("invoke start actor=%s session=%s", actor_id, session_id)

    tools = await load_gateway_tools(
        gateway_url=GATEWAY_URL,
        token_url=COGNITO_TOKEN_URL,
        client_id=COGNITO_CLIENT_ID,
        client_secret_arn=COGNITO_CLIENT_SECRET_ARN,
        scope=GATEWAY_SCOPE,
        region_name=AWS_REGION,
    )
    graph = build_graph(_llm, tools)

    history = _memory.load_history(actor_id=actor_id, session_id=session_id)
    result = await graph.ainvoke({"messages": history + [HumanMessage(content=prompt)]})

    final_message = result["messages"][-1]
    response_text = final_message.content if isinstance(final_message.content, str) else str(final_message.content)

    _memory.save_turn(actor_id=actor_id, session_id=session_id, user_text=prompt, assistant_text=response_text)

    return {"result": response_text}


if __name__ == "__main__":
    app.run()
