"""
Run with: pytest tests/test_lambda_handler.py
No AWS credentials needed - boto3 clients are patched out entirely.
"""

import datetime
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).parent.parent / "tools_lambda"))

import handler  # noqa: E402


def _fake_context(tool_name: str):
    return SimpleNamespace(client_context=SimpleNamespace(custom={"bedrockAgentCoreToolName": tool_name}))


def test_strips_target_name_prefix(monkeypatch):
    monkeypatch.setattr(handler, "cloudwatch", MagicMock())
    handler.cloudwatch.describe_alarms.return_value = {"MetricAlarms": []}

    result = handler.lambda_handler({}, _fake_context("CloudwatchTarget___check_cloudwatch_alarms"))

    assert result == {"alarm_count": 0, "alarms": []}
    handler.cloudwatch.describe_alarms.assert_called_once()


def test_check_cloudwatch_alarms_shapes_response(monkeypatch):
    monkeypatch.setattr(handler, "cloudwatch", MagicMock())
    handler.cloudwatch.describe_alarms.return_value = {
        "MetricAlarms": [
            {
                "AlarmName": "high-cpu-prod",
                "Namespace": "AWS/EC2",
                "MetricName": "CPUUtilization",
                "StateReason": "Threshold Crossed",
                "StateUpdatedTimestamp": datetime.datetime(2026, 7, 30, 12, 0, 0, tzinfo=datetime.timezone.utc),
            }
        ]
    }

    result = handler.lambda_handler({}, _fake_context("t___check_cloudwatch_alarms"))

    assert result["alarm_count"] == 1
    assert result["alarms"][0]["alarm_name"] == "high-cpu-prod"


def test_namespace_prefix_forwarded_to_boto_call(monkeypatch):
    monkeypatch.setattr(handler, "cloudwatch", MagicMock())
    handler.cloudwatch.describe_alarms.return_value = {"MetricAlarms": []}

    handler.lambda_handler({"namespace_prefix": "prod-"}, _fake_context("t___check_cloudwatch_alarms"))

    _, kwargs = handler.cloudwatch.describe_alarms.call_args
    assert kwargs["AlarmNamePrefix"] == "prod-"


def test_ec2_instance_status_happy_path(monkeypatch):
    monkeypatch.setattr(handler, "ec2", MagicMock())
    handler.ec2.describe_instance_status.return_value = {
        "InstanceStatuses": [
            {
                "InstanceState": {"Name": "running"},
                "SystemStatus": {"Status": "ok"},
                "InstanceStatus": {"Status": "ok"},
                "AvailabilityZone": "us-east-1a",
            }
        ]
    }
    handler.ec2.describe_instances.return_value = {
        "Reservations": [
            {
                "Instances": [
                    {
                        "InstanceType": "m6g.large",
                        "LaunchTime": datetime.datetime(2026, 6, 1, tzinfo=datetime.timezone.utc),
                    }
                ]
            }
        ]
    }

    result = handler.lambda_handler(
        {"instance_id": "i-0123456789abcdef0"}, _fake_context("t___get_ec2_instance_status")
    )

    assert result["state"] == "running"
    assert result["instance_type"] == "m6g.large"


def test_ec2_missing_instance_id_returns_error(monkeypatch):
    monkeypatch.setattr(handler, "ec2", MagicMock())

    result = handler.lambda_handler({}, _fake_context("t___get_ec2_instance_status"))

    assert "error" in result
    handler.ec2.describe_instance_status.assert_not_called()


def test_ec2_unknown_instance_returns_error(monkeypatch):
    monkeypatch.setattr(handler, "ec2", MagicMock())
    handler.ec2.describe_instance_status.return_value = {"InstanceStatuses": []}

    result = handler.lambda_handler({"instance_id": "i-doesnotexist"}, _fake_context("t___get_ec2_instance_status"))

    assert "error" in result


def test_unknown_tool_name_returns_error():
    result = handler.lambda_handler({}, _fake_context("t___some_other_tool"))
    assert "error" in result


def test_missing_client_context_returns_error():
    result = handler.lambda_handler({}, SimpleNamespace())
    assert "error" in result


def test_boto_exception_is_caught_not_raised(monkeypatch):
    monkeypatch.setattr(handler, "cloudwatch", MagicMock())
    handler.cloudwatch.describe_alarms.side_effect = RuntimeError("throttled")

    result = handler.lambda_handler({}, _fake_context("t___check_cloudwatch_alarms"))

    assert "error" in result
    assert "throttled" in result["error"]
