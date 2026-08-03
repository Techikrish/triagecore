"""
Backs two AgentCore Gateway tools, both read-only on purpose: an agent that
can only look at things is a much smaller blast radius than one that can
also change them. If you extend this to take actions (restart an instance,
silence an alarm), put a human approval step in front of it - don't let the
model's own judgment be the only gate.

Contract verified against AWS's own Gateway Lambda-target documentation
(docs.aws.amazon.com/bedrock-agentcore, "AWS Lambda function targets"):

- `event` is the tool's input properties as a flat dict - NOT wrapped in a
  {"toolName": ..., "parameters": ...} envelope. Some older blog posts show
  that wrapped shape; as of GA, it's flat.
- the tool name arrives via context.client_context.custom['bedrockAgentCoreToolName'],
  prefixed with the gateway target's name and a "___" (triple underscore)
  delimiter, e.g. "CloudwatchTarget___check_cloudwatch_alarms". Strip it
  before dispatching.
"""

from __future__ import annotations

import json
from typing import Any, Dict

import boto3

TOOL_NAME_DELIMITER = "___"

cloudwatch = boto3.client("cloudwatch")
ec2 = boto3.client("ec2")


def check_cloudwatch_alarms(event: Dict[str, Any]) -> Dict[str, Any]:
    """List alarms currently in ALARM state, optionally filtered by name prefix."""
    kwargs: Dict[str, Any] = {"StateValue": "ALARM", "MaxRecords": 50}
    prefix = event.get("namespace_prefix")
    if prefix:
        kwargs["AlarmNamePrefix"] = prefix

    response = cloudwatch.describe_alarms(**kwargs)
    alarms = [
        {
            "alarm_name": alarm["AlarmName"],
            "namespace": alarm.get("Namespace"),
            "metric_name": alarm.get("MetricName"),
            "reason": alarm.get("StateReason"),
            "since": alarm["StateUpdatedTimestamp"].isoformat(),
        }
        for alarm in response.get("MetricAlarms", [])
    ]
    return {"alarm_count": len(alarms), "alarms": alarms}


def get_ec2_instance_status(event: Dict[str, Any]) -> Dict[str, Any]:
    """Instance state plus system/instance status checks for one instance ID."""
    instance_id = event.get("instance_id")
    if not instance_id:
        return {"error": "instance_id is required"}

    status_resp = ec2.describe_instance_status(InstanceIds=[instance_id], IncludeAllInstances=True)
    statuses = status_resp.get("InstanceStatuses", [])
    if not statuses:
        return {"error": f"no such instance: {instance_id}"}

    status = statuses[0]
    describe_resp = ec2.describe_instances(InstanceIds=[instance_id])
    instance = describe_resp["Reservations"][0]["Instances"][0]

    return {
        "instance_id": instance_id,
        "instance_type": instance.get("InstanceType"),
        "state": status["InstanceState"]["Name"],
        "system_status": status["SystemStatus"]["Status"],
        "instance_status": status["InstanceStatus"]["Status"],
        "availability_zone": status.get("AvailabilityZone"),
        "launch_time": instance["LaunchTime"].isoformat(),
    }


_DISPATCH = {
    "check_cloudwatch_alarms": check_cloudwatch_alarms,
    "get_ec2_instance_status": get_ec2_instance_status,
}


def lambda_handler(event: Dict[str, Any], context) -> Dict[str, Any]:
    try:
        custom = context.client_context.custom
        full_tool_name = custom["bedrockAgentCoreToolName"]
    except AttributeError:
        return {"error": "no client context - this function is meant to be invoked via an AgentCore Gateway target"}

    if TOOL_NAME_DELIMITER in full_tool_name:
        tool_name = full_tool_name[full_tool_name.index(TOOL_NAME_DELIMITER) + len(TOOL_NAME_DELIMITER):]
    else:
        tool_name = full_tool_name

    handler_fn = _DISPATCH.get(tool_name)
    if handler_fn is None:
        return {"error": f"unknown tool: {tool_name}"}

    try:
        return handler_fn(event)
    except Exception as exc:  # noqa: BLE001 - surface the failure to the agent instead of a bare 500
        return {"error": f"{tool_name} failed: {exc}"}


if __name__ == "__main__":
    # Quick local sanity check without a real Lambda context - see
    # tests/test_lambda_handler.py for the real test suite with mocked boto3.
    print(json.dumps({"note": "run via pytest, not directly"}))
