# The Runtime resource itself. Two things that bite people on a first
# deploy, neither of which Terraform will catch for you at plan time:
#
# 1. container_uri has to point at an image that already exists in ECR.
#    Terraform can't build-and-push for you inline, so the real sequence is
#    `terraform apply -target=aws_ecr_repository.agent`, then
#    scripts/build_and_push.sh, then `terraform apply` for everything else -
#    or pass container_image_uri as a -var after the first push. A plain
#    `terraform apply` from a completely clean repo will fail here. This is
#    the same chicken-and-egg problem people solve with a CodeBuild
#    null_resource wired into the apply; that's a reasonable next step, left
#    out here to keep the moving pieces countable.
#
# 2. The image has to be ARM64. AgentCore Runtime is Graviton-only - an
#    amd64 image (the default if you `docker build` on most laptops without
#    specifying a platform) gets rejected. See agent/Dockerfile and
#    scripts/build_and_push.sh.
resource "aws_bedrockagentcore_agent_runtime" "this" {
  agent_runtime_name = replace(var.project_name, "-", "_")
  role_arn            = aws_iam_role.runtime.arn
  description         = "Read-only DevOps triage agent - CloudWatch alarms and EC2 status."

  agent_runtime_artifact {
    container_configuration {
      container_uri = var.container_image_uri
    }
  }

  network_configuration {
    network_mode = "PUBLIC" # see README's "hardening" section for the VPC alternative
  }

  protocol_configuration {
    server_protocol = "HTTP"
  }

  authorizer_configuration {
    custom_jwt_authorizer {
      discovery_url = local.cognito_discovery_url
      # Same Cognito-access-token reasoning as the Gateway - see gateway.tf.
      allowed_clients = [aws_cognito_user_pool_client.agent.id]
    }
  }

  lifecycle_configuration {
    idle_runtime_session_timeout = var.idle_session_timeout_seconds
    max_lifetime                 = 3600
  }

  environment_variables = {
    AWS_REGION                 = var.aws_region
    BEDROCK_MODEL_ID            = var.bedrock_model_id
    GATEWAY_URL                 = aws_bedrockagentcore_gateway.this.gateway_url
    COGNITO_TOKEN_URL           = local.cognito_token_url
    COGNITO_CLIENT_ID           = aws_cognito_user_pool_client.agent.id
    COGNITO_CLIENT_SECRET_ARN   = aws_secretsmanager_secret.cognito_client_secret.arn
    GATEWAY_SCOPE                = local.gateway_scope
    MEMORY_ID                    = aws_bedrockagentcore_memory.this.id
  }

  tags = var.tags

  depends_on = [
    aws_iam_role_policy.runtime,
  ]
}
