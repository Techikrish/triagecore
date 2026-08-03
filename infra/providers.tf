# AgentCore resources landed in hashicorp/aws starting ~v6.18 (July 2025) and
# kept gaining arguments through GA and into 2026. Pin a floor, not a ceiling -
# `terraform init -upgrade` before you apply, and diff the plan against what
# this file expects if you land on something much newer.
terraform {
  required_version = ">= 1.9.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 6.21.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = ">= 2.4.0"
    }
  }
}

provider "aws" {
  region = var.aws_region
}
