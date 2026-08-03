data "archive_file" "tools_lambda" {
  type        = "zip"
  source_dir  = "${path.module}/../tools_lambda"
  output_path = "${path.module}/.build/tools_lambda.zip"
  excludes    = ["requirements.txt"]
}

resource "aws_lambda_function" "tools" {
  function_name    = "${var.project_name}-tools"
  role             = aws_iam_role.lambda.arn
  handler          = "handler.lambda_handler"
  runtime          = "python3.13"
  architectures    = ["arm64"] # match the agent container's platform; not load-bearing for Lambda itself, just consistent
  filename         = data.archive_file.tools_lambda.output_path
  source_code_hash = data.archive_file.tools_lambda.output_base64sha256
  timeout          = 15
  memory_size      = 256

  tags = var.tags
}

resource "aws_cloudwatch_log_group" "tools_lambda" {
  name              = "/aws/lambda/${aws_lambda_function.tools.function_name}"
  retention_in_days = var.log_retention_days
  tags              = var.tags
}

# The Gateway invokes this function directly (not through a Function URL or
# API Gateway) - it needs its own resource-based policy grant, separate from
# the gateway role's lambda:InvokeFunction permission in iam.tf. Both sides
# of this handshake are required: the gateway role says "I may call Lambda
# functions like this one", this policy says "the Gateway service may call
# me". Miss either half and you get an AccessDenied that looks identical
# from the Gateway's side either way.
resource "aws_lambda_permission" "gateway_invoke" {
  statement_id  = "AllowAgentCoreGatewayInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.tools.function_name
  principal     = "bedrock-agentcore.amazonaws.com"
  source_arn    = aws_bedrockagentcore_gateway.this.gateway_arn
}
