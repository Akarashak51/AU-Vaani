# Verifies who you are, which AWS Free Tier plan/credits you have, and your default Region.
# NOTE: the Free Tier API (`aws freetier ...`) is served from us-east-1 only, so --region is pinned for those calls.
$ErrorActionPreference = "Stop"
Write-Host "=== AWS Caller Identity ===" -ForegroundColor Cyan
aws sts get-caller-identity

Write-Host "`n=== AWS Free Tier Account Plan (FREE / PAID, expiry, credits) ===" -ForegroundColor Cyan
aws freetier get-account-plan-state --region us-east-1

Write-Host "`n=== Free Tier usage vs limits (first page) ===" -ForegroundColor Cyan
aws freetier get-free-tier-usage --region us-east-1 --max-results 20

Write-Host "`n=== Default Region (expected: ap-south-1) ===" -ForegroundColor Cyan
aws configure get region
