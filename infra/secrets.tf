# The Cognito app client secret is a credential, not config - it shouldn't
# sit in plaintext environment_variables on the Runtime resource (anyone
# with read access to describe the runtime can see those). Store it in
# Secrets Manager instead, pass only the secret's ARN as an env var, and let
# the runtime role fetch the value at cold start via GetSecretValue (scoped
# in iam.tf to this one secret).
resource "aws_secretsmanager_secret" "cognito_client_secret" {
  name                    = "${var.project_name}/cognito-client-secret"
  recovery_window_in_days = 0 # fine for a demo; use the default (30) in a real deployment so accidental deletes are recoverable

  tags = var.tags
}

resource "aws_secretsmanager_secret_version" "cognito_client_secret" {
  secret_id     = aws_secretsmanager_secret.cognito_client_secret.id
  secret_string = aws_cognito_user_pool_client.agent.client_secret
}
