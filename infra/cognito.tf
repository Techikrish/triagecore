# Machine-to-machine auth for TriageCore. There's no human login here - the
# Runtime and the Gateway both validate a client_credentials access token,
# and the only caller in this demo is whatever you invoke the agent with
# (scripts/invoke.py, or your own on-call tooling).
#
# The subtlety that costs people real debugging time: a Cognito
# client_credentials grant issues an ACCESS token, and Cognito access tokens
# do not carry an `aud` claim - only ID tokens do, and there's no ID token in
# an M2M flow (there's no authenticated human to issue one for). If you wire
# AgentCore's custom_jwt_authorizer to check `allowed_audience`, it has
# nothing to match against and you'll get opaque 403s. `allowed_clients`
# checks the token's `client_id` claim instead, which Cognito access tokens
# do carry - that's what gateway.tf and runtime.tf both use.

resource "aws_cognito_user_pool" "this" {
  name = "${var.project_name}-pool"
  tags = var.tags
}

resource "aws_cognito_user_pool_domain" "this" {
  domain       = "${var.project_name}-${data.aws_caller_identity.current.account_id}"
  user_pool_id = aws_cognito_user_pool.this.id
}

resource "aws_cognito_resource_server" "this" {
  identifier   = "${var.project_name}-resource"
  name         = "${var.project_name}-resource"
  user_pool_id = aws_cognito_user_pool.this.id

  scope {
    scope_name        = "invoke"
    scope_description = "Permission to invoke the TriageCore gateway and runtime"
  }
}

resource "aws_cognito_user_pool_client" "agent" {
  name         = "${var.project_name}-agent-client"
  user_pool_id = aws_cognito_user_pool.this.id

  generate_secret                     = true
  allowed_oauth_flows                 = ["client_credentials"]
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_scopes                = ["${aws_cognito_resource_server.this.identifier}/invoke"]
  supported_identity_providers        = ["COGNITO"]
}

data "aws_caller_identity" "current" {}

locals {
  cognito_discovery_url = "https://cognito-idp.${var.aws_region}.amazonaws.com/${aws_cognito_user_pool.this.id}/.well-known/openid-configuration"
  cognito_token_url     = "https://${aws_cognito_user_pool_domain.this.domain}.auth.${var.aws_region}.amazoncognito.com/oauth2/token"
  gateway_scope          = "${aws_cognito_resource_server.this.identifier}/invoke"
}
