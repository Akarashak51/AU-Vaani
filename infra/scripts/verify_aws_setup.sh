#!/usr/bin/env bash
# Read-only checks that the AWS assumptions in docs/11_AWS_FREE_TIER_SETUP.md hold for YOUR account.
# Usage: ./infra/scripts/verify_aws_setup.sh [REGION]   (default ap-south-1)
set -uo pipefail
REGION="${1:-ap-south-1}"
ok()   { echo "[ OK ] $*"; }
warn() { echo "[WARN] $*"; }

echo "== Identity =="; aws sts get-caller-identity --output text >/dev/null 2>&1 && ok "credentials work" || { warn "aws CLI not authenticated"; exit 1; }

echo "== Plan (Free plan cannot use Amazon Transcribe) =="
aws freetier get-account-plan-state --region us-east-1 --query '{plan:accountPlanType,status:accountPlanStatus}' --output text 2>/dev/null \
  || warn "could not read plan (older account, or missing freetier:GetAccountPlanState permission)"

echo "== EC2 instance types eligible in $REGION =="
aws ec2 describe-instance-types --region "$REGION" --filters Name=free-tier-eligible,Values=true \
  --query 'InstanceTypes[*].InstanceType' --output text | tr '\t' '\n' | sort | tr '\n' ' '; echo

echo "== Bedrock India (geographic) inference profiles in $REGION =="
PROFILES=$(aws bedrock list-inference-profiles --region "$REGION" \
  --query "inferenceProfileSummaries[?starts_with(inferenceProfileId, 'in.')].inferenceProfileId" --output text 2>/dev/null)
if [ -n "$PROFILES" ]; then ok "India-only profiles: $PROFILES"; else warn "no 'in.' profiles visible (model access not enabled, or not allowed on this plan)"; fi
echo "Configured BEDROCK_MODEL_ID: ${BEDROCK_MODEL_ID:-<unset>}  (must start with 'in.' for India-only inference)"

echo "== Polly voice (Kajal, neural, en-IN) =="
aws polly describe-voices --region "$REGION" --engine neural --language-code en-IN \
  --query "Voices[?Id=='Kajal'].[Id,SupportedEngines[0]]" --output text 2>/dev/null | grep -q Kajal && ok "Kajal available" || warn "Kajal not visible in $REGION"

echo "== Titan Text Embeddings V2 available in $REGION (needed only if EMBED_MODE=bedrock) =="
aws bedrock list-foundation-models --region "$REGION" --query "modelSummaries[?modelId=='amazon.titan-embed-text-v2:0'].modelId" --output text 2>/dev/null | grep -q titan \
  && ok "available" || warn "not listed in $REGION - keep --embed-mode mock or index from a Region that offers it"

echo "== Transcribe streaming permission =="
aws transcribe list-vocabularies --region "$REGION" --max-results 1 >/dev/null 2>&1 && ok "Transcribe reachable" \
  || warn "Transcribe not reachable - it is a Paid-plan-only service on new accounts (upgrade the plan; credits still apply)"
