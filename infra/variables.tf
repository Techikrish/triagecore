variable "project_name" {
  description = "Short, unique name used as a prefix across all resources."
  type        = string
  default     = "triagecore"
}

variable "aws_region" {
  description = "Where everything gets deployed. Bedrock model access and AgentCore availability both vary by region - check both before changing this."
  type        = string
  default     = "us-east-1"
}

variable "bedrock_model_id" {
  description = "Bedrock model ID/inference profile for the agent's LLM calls. Model IDs are not stable - verify with `aws bedrock list-inference-profiles` before deploying rather than trusting this default blindly."
  type        = string
  default     = "global.anthropic.claude-sonnet-4-5-20250929-v1:0"
}

variable "container_image_uri" {
  description = "Full ECR image URI (with tag or digest) for the agent container. Must already exist in the repo created by ecr.tf before you apply runtime.tf - see scripts/build_and_push.sh. This is the chicken-and-egg step Terraform can't fully own for you unless you add a CodeBuild/null_resource trigger."
  type        = string
}

variable "idle_session_timeout_seconds" {
  description = "How long a session can sit idle before AgentCore Runtime tears down its microVM."
  type        = number
  default     = 900
}

variable "log_retention_days" {
  type    = number
  default = 30
}

variable "tags" {
  type    = map(string)
  default = {}
}
