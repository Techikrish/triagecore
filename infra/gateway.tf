# One Gateway, two targets. Both targets point at the same Lambda function -
# the tool_schema on each target is what actually defines a distinct MCP
# tool; the Lambda dispatches between them at runtime by reading
# bedrockAgentCoreToolName off the invocation context (see
# tools_lambda/handler.py). A single gateway_target's tool_schema describes
# exactly one tool, so two tools means two target resources against the same
# lambda_arn.
#
# A note on inline_payload below: AWS's own docs describe two ways to supply
# a tool schema - upload it to S3, or "paste the definition inline" - which
# reads as a single JSON blob rather than a deeply-nested set of HCL
# sub-blocks (SchemaDefinition is recursive/polymorphic - its shape changes
# by "type" - which HCL blocks model awkwardly). We build that JSON with
# jsonencode() against the exact ToolDefinition shape AWS documents (name,
# description, inputSchema, outputSchema), which is the part verified
# directly against AWS's Lambda-target docs. Confirm the surrounding
# attribute name (inline_payload vs something else) with
# `terraform providers schema -json` against your installed provider version
# before you apply - that's the one piece here reconstructed from notes
# rather than a fresh read this session.

resource "aws_bedrockagentcore_gateway" "this" {
  name          = "${var.project_name}-gateway"
  role_arn      = aws_iam_role.gateway.arn
  protocol_type = "MCP"

  protocol_configuration {
    mcp {
      supported_versions = ["2025-06-18"]
      instructions       = "Read-only AWS infrastructure diagnostics: CloudWatch alarm state and EC2 instance status."
    }
  }

  authorizer_type = "CUSTOM_JWT"

  authorizer_configuration {
    custom_jwt_authorizer {
      discovery_url = local.cognito_discovery_url
      # Cognito client_credentials access tokens carry `client_id`, not
      # `aud` - see cognito.tf for the full explanation. Using
      # allowed_audience here instead would silently reject every valid
      # token.
      allowed_clients = [aws_cognito_user_pool_client.agent.id]
    }
  }

  tags = var.tags
}

locals {
  check_alarms_tool_definition = jsonencode({
    name        = "check_cloudwatch_alarms"
    description = "List CloudWatch alarms currently in ALARM state, optionally filtered by alarm-name prefix."
    inputSchema = {
      type = "object"
      properties = {
        namespace_prefix = {
          type        = "string"
          description = "Optional alarm-name prefix to filter by, e.g. 'prod-'."
        }
      }
    }
    outputSchema = {
      type = "object"
      properties = {
        alarm_count = { type = "integer" }
        alarms      = { type = "array", items = { type = "object" } }
      }
    }
  })

  ec2_status_tool_definition = jsonencode({
    name        = "get_ec2_instance_status"
    description = "Get instance state and system/instance status checks for one EC2 instance."
    inputSchema = {
      type = "object"
      properties = {
        instance_id = {
          type        = "string"
          description = "The EC2 instance ID, e.g. i-0123456789abcdef0."
        }
      }
      required = ["instance_id"]
    }
    outputSchema = {
      type = "object"
      properties = {
        instance_id   = { type = "string" }
        state         = { type = "string" }
        system_status = { type = "string" }
      }
    }
  })
}

resource "aws_bedrockagentcore_gateway_target" "cloudwatch_alarms" {
  gateway_identifier = aws_bedrockagentcore_gateway.this.id
  name                = "CloudwatchAlarms"

  target_configuration {
    mcp {
      lambda {
        lambda_arn = aws_lambda_function.tools.arn

        tool_schema {
          inline_payload = local.check_alarms_tool_definition
        }
      }
    }
  }

  # Lambda targets are invoked using the Gateway's own execution role
  # (aws_iam_role.gateway, granted lambda:InvokeFunction in iam.tf) rather
  # than a separate egress credential - there's no third-party API key or
  # OAuth2 provider in the loop for this target type.
  credential_provider_configurations {
    credential_provider_type = "GATEWAY_IAM_ROLE"
  }
}

resource "aws_bedrockagentcore_gateway_target" "ec2_status" {
  gateway_identifier = aws_bedrockagentcore_gateway.this.id
  name                = "Ec2Status"

  target_configuration {
    mcp {
      lambda {
        lambda_arn = aws_lambda_function.tools.arn

        tool_schema {
          inline_payload = local.ec2_status_tool_definition
        }
      }
    }
  }

  credential_provider_configurations {
    credential_provider_type = "GATEWAY_IAM_ROLE"
  }
}
