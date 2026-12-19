#!/usr/bin/env bash
set -euo pipefail

EC2_ID="${1:?Usage: start_env.sh <EC2_INSTANCE_ID> <RDS_DB_IDENTIFIER> [REGION]}"
RDS_ID="${2:?Usage: start_env.sh <EC2_INSTANCE_ID> <RDS_DB_IDENTIFIER> [REGION]}"
REGION="${3:-ap-south-1}"

STATUS="$(aws rds describe-db-instances --db-instance-identifier "${RDS_ID}" --region "${REGION}" --query 'DBInstances[0].DBInstanceStatus' --output text)"
if [ "${STATUS}" = "stopped" ]; then
  echo "[INFO] Starting RDS instance ${RDS_ID} in ${REGION}..."
  aws rds start-db-instance --db-instance-identifier "${RDS_ID}" --region "${REGION}" >/dev/null
else
  echo "[SKIP] RDS ${RDS_ID} is '${STATUS}' (already running or changing state)."
fi

echo "[INFO] Waiting for RDS to become available (several minutes)..."
aws rds wait db-instance-available --db-instance-identifier "${RDS_ID}" --region "${REGION}"

echo "[INFO] Starting EC2 instance ${EC2_ID} in ${REGION}..."
aws ec2 start-instances --instance-ids "${EC2_ID}" --region "${REGION}" >/dev/null
aws ec2 wait instance-running --instance-ids "${EC2_ID}" --region "${REGION}"

echo "[OK] Environment is starting. Verify GET /api/v1/ready (postgres=up, redis=up) before any demo."
