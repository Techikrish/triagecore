#!/usr/bin/env bash
# Builds the agent container for ARM64 and pushes it to the ECR repo that
# infra/ecr.tf creates. Run this after `terraform apply -target=aws_ecr_repository.agent`
# and before the full `terraform apply` (which needs an image to already
# exist at container_image_uri).
#
# Requires: docker with buildx (Docker Desktop and most recent installs have
# this by default - `docker buildx version` to check), AWS CLI configured.
set -euo pipefail

PROJECT_NAME="${PROJECT_NAME:-triagecore}"
AWS_REGION="${AWS_REGION:-us-east-1}"
AWS_ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
REPO_URL="${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com/${PROJECT_NAME}-agent"
TAG="${1:-latest}"

echo "Building ${REPO_URL}:${TAG} for linux/arm64..."

aws ecr get-login-password --region "${AWS_REGION}" \
  | docker login --username AWS --password-stdin "${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"

docker buildx build \
  --platform linux/arm64 \
  -t "${REPO_URL}:${TAG}" \
  --push \
  "$(dirname "$0")/../agent"

echo ""
echo "Pushed. Set this in terraform.tfvars (or pass as -var):"
echo "  container_image_uri = \"${REPO_URL}:${TAG}\""
