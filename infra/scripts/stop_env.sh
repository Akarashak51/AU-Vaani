#!/usr/bin/env bash
set -euo pipefail

EC2_ID="${1:?Usage: stop_env.sh <EC2_INSTANCE_ID> <RDS_DB_IDENTIFIER> [REGION]}"
RDS_ID="${2:?Usage: stop_env.sh <EC2_INSTANCE_ID> <RDS_DB_IDENTIFIER> [REGION]}"
REGION="${3:-ap-south-1}"

echo "[INFO] Stopping EC2 instance ${EC2_ID} in ${REGION}..."
aws ec2 stop-instances --instance-ids "${EC2_ID}" --region "${REGION}" >/dev/null

STATUS="$(aws rds describe-db-instances --db-instance-identifier "${RDS_ID}" --region "${REGION}" --query 'DBInstances[0].DBInstanceStatus' --output text)"
if [ "${STATUS}" = "available" ]; then
  echo "[INFO] Stopping RDS instance ${RDS_ID} (status: ${STATUS})..."
  aws rds stop-db-instance --db-instance-identifier "${RDS_ID}" --region "${REGION}" >/dev/null
else
  echo "[SKIP] RDS ${RDS_ID} is '${STATUS}', not 'available' - nothing to stop."
fi

echo "[NOTE] AWS automatically restarts a stopped RDS instance after 7 consecutive days - re-run this weekly."
echo "[NOTE] ElastiCache nodes CANNOT be stopped and keep billing (~cache.t4g.micro hourly rate)."
echo "       Delete the cache cluster between demo weeks (take a snapshot first if you need its data); it only holds ephemeral state."
echo "[OK] Stop requests submitted."
