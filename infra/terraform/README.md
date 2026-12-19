# AU Vaani — AWS `ap-south-1` Terraform Stack

Strictly aligned with the **AUreka Searce-managed AWS Sandbox SCPs** (`docs/12_HACKATHON_AWS_SANDBOX_GUIDE.md`) and **PostgreSQL-only audit architecture** (`ADR-004`):
* Region locked to **`ap-south-1` (Mumbai)** with Bedrock cross-region IAM condition `["ap-south-1", "ap-south-2"]`.
* **Zero IAM users or access keys** — uses IAM Identity Center (`aws sso login`) locally and an EC2 IAM instance profile at runtime.
* **Zero SSH port 22** — connect via **AWS SSM Session Manager** (`terraform output -raw ssm_connect_command`).
* **Cost-guarded:** No NAT Gateway, only 1 public IPv4 (EC2), `cpu_credits = "standard"`, `db.t3.micro` (private), `cache.t4g.micro` Valkey TLS (private), 7-day CloudWatch log retention, and `create_budget = false` by default so it never triggers an SCP deny on `Team-Budget-100USD`.

## Deploy (PowerShell / Bash)
```bash
aws sso login --profile au-team
export AWS_PROFILE=au-team   # PowerShell: $env:AWS_PROFILE = "au-team"

cd infra/terraform
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform fmt -check -recursive
terraform validate
terraform plan -out=tfplan
terraform apply tfplan
```

## Overnight Cost Stop & Post-Hackathon Teardown
```bash
# Stop EC2 & RDS overnight (re-check every 7 days because RDS auto-restarts)
./infra/scripts/stop_env.sh <EC2_ID> <RDS_ID> ap-south-1

# Full cleanup when finished
cd infra/terraform && terraform destroy
```
