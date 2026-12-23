#!/usr/bin/env bash
# Puts the MCP server on AWS Lambda, or updates it. Needs the AWS CLI (signed in) and Python 3.
#   ./deploy.sh           build and deploy
#   ./deploy.sh build     only build the .build folder
#   ./deploy.sh remove    take everything down again
set -euo pipefail
cd "$(dirname "$0")"
STACK=family-mealprep
ROOT=../..

build() {
  echo "Building..."
  rm -rf .build
  mkdir -p .build/mcp-server .build/skills/family-mealprep/scripts
  # Lambda runs Linux, so fetch Linux packages whatever computer this is
  python3 -m pip install --quiet --disable-pip-version-check --target .build --only-binary=:all: --implementation cp \
    --python-version 3.13 --platform "${PLATFORM:-manylinux2014_aarch64}" -r requirements.txt
  cp lambda_handler.py .build/
  cp ../server.py .build/mcp-server/
  cp -R "$ROOT/skills/family-mealprep/data" .build/skills/family-mealprep/
  cp "$ROOT/skills/family-mealprep/scripts/plan_week.py" .build/skills/family-mealprep/scripts/
}

case "${1:-deploy}" in build) build; exit;; deploy|remove) ;; *) echo "Use: ./deploy.sh [build|remove]" >&2; exit 1;; esac

command -v aws >/dev/null || { echo "The AWS CLI is not installed. See step 2 in README.md." >&2; exit 1; }
ACCOUNT=$(aws sts get-caller-identity --query Account --output text) || { echo "Not signed in to AWS. See step 3 in README.md." >&2; exit 1; }
REGION=${AWS_REGION:-${AWS_DEFAULT_REGION:-$(aws configure get region || true)}}
[ -n "$REGION" ] || { echo "No AWS region set. Run: aws configure set region us-east-1" >&2; exit 1; }
export AWS_REGION=$REGION AWS_DEFAULT_REGION=$REGION
BUCKET=$STACK-deploy-$ACCOUNT-$REGION
echo "AWS account $ACCOUNT, region $REGION"

if [ "${1:-deploy}" = remove ]; then
  read -r -p "Remove the server from this account? Type yes: " answer
  [ "$answer" = yes ] || { echo "Nothing removed."; exit 1; }
  aws cloudformation delete-stack --stack-name "$STACK"
  aws cloudformation wait stack-delete-complete --stack-name "$STACK"
  if aws s3api head-bucket --bucket "$BUCKET" >/dev/null 2>&1; then aws s3 rb "s3://$BUCKET" --force >/dev/null; fi
  echo "Removed."
  exit
fi

build
aws s3api head-bucket --bucket "$BUCKET" >/dev/null 2>&1 || aws s3 mb "s3://$BUCKET" >/dev/null
# AWS wants 100 left over for other functions. New accounts have a low limit, which already caps the cost.
LIMIT=$(aws lambda get-account-settings --query AccountLimit.UnreservedConcurrentExecutions --output text)
CAP=0; if [ "$LIMIT" -ge 105 ] || aws cloudformation describe-stacks --stack-name "$STACK" --query 'Stacks[0].Parameters[0].ParameterValue' --output text 2>/dev/null | grep -qx 5; then CAP=5; fi

echo "Deploying (a minute or two)..."
aws cloudformation package --template-file template.yaml --s3-bucket "$BUCKET" --output-template-file .build.yaml >/dev/null
aws cloudformation deploy --template-file .build.yaml --stack-name "$STACK" --no-fail-on-empty-changeset \
  --capabilities CAPABILITY_IAM CAPABILITY_AUTO_EXPAND --parameter-overrides MaxAtOnce="$CAP"
URL=$(aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs[?OutputKey=='Url'].OutputValue" --output text)mcp

echo "Checking it answers..."
HELLO='{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"deploy-check","version":"1"}}}'
if curl -sS --max-time 30 --retry 5 --retry-delay 3 --retry-all-errors --fail -H 'Content-Type: application/json' \
     -H 'Accept: application/json, text/event-stream' -d "$HELLO" "$URL" | grep -q family-mealprep; then
  echo; echo "Your server is live. Add this address to your AI app:"; echo "  $URL"
else
  echo "Deployed, but it did not answer at $URL. See Problems in README.md." >&2; exit 1
fi
