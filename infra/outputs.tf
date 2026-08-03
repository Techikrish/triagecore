output "ecr_repository_url" {
  value       = aws_ecr_repository.agent.repository_url
  description = "Push the agent image here before applying the runtime (see scripts/build_and_push.sh)."
}

output "aws_region" {
  value = var.aws_region
}

output "agent_runtime_arn" {
  value = aws_bedrockagentcore_agent_runtime.this.agent_runtime_arn
}

output "gateway_url" {
  value = aws_bedrockagentcore_gateway.this.gateway_url
}

output "memory_id" {
  value = aws_bedrockagentcore_memory.this.id
}

output "cognito_token_url" {
  value = local.cognito_token_url
}

output "cognito_client_id" {
  value = aws_cognito_user_pool_client.agent.id
}

output "cognito_client_secret_arn" {
  value = aws_secretsmanager_secret.cognito_client_secret.arn
}

output "gateway_scope" {
  value = local.gateway_scope
}
