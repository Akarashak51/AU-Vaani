# 12 — AUreka Official AWS Sandbox Account Guide (Searce-Managed)

| Metadata | Detail |
| :--- | :--- |
| **Access Portal URL** | `https://au-sfb-poc.awsapps.com/start` |
| **Auth Method** | AWS IAM Identity Center (SSO) + MFA (8-hour sessions; no IAM users/access keys) |
| **Permission Set** | `TeamDeveloper` (PowerUser + IAM role creation) |
| **Primary Region** | Asia Pacific (Mumbai), `ap-south-1` |
| **Team Budget** | **USD 100** (`Team-Budget-100USD`, read-only) |
| **Support Hours** | 10:00 AM – 6:00 PM IST (2-hour TAT) |
| **Support Channels** | Google Chat Space: `AU AI-Hackthon \| External` (centralised Excel sheet) |
| **Support Email** | `project.aubanksupport@searce.com` & `kunjesh.parekh@aubank.in` |

## AWS CLI v2 SSO Login
```powershell
aws configure sso
# SSO session name: au-hackathon
# SSO start URL:    https://au-sfb-poc.awsapps.com/start
# SSO region:       ap-south-1
# Role:             TeamDeveloper
# Default region:   ap-south-1
# Output format:    json
# Profile name:     au-team

aws sso login --profile au-team
aws sts get-caller-identity --profile au-team
$env:AWS_PROFILE = "au-team"
```

## Budget Alert Thresholds (Treat $90 as Real Limit)
* **15% ($15) / 30% ($30) / 50% ($50) / 80% ($80) / 90% ($90):** Automated email alerts (billing lags several hours).
* **100% ($100):** New activity blocked, running EC2 & RDS stopped, account moved to Suspended OU.

## Key SCP Guardrails (Intentional Explicit Denies)
* Regional resources must stay in `ap-south-1` (Bedrock cross-region & global services excepted).
* Creating IAM users, access keys, or console passwords is **blocked** — use IAM roles + SSO only.
* Changing `OrganizationAccountAccessRole`, leaving the org, or editing `Team-Budget-100USD` is **blocked**.
* EC2 allowed families: `t2`, `t3`, `t3a`, `t4g`, and `m5`/`m6i`/`c5` (`large`/`xlarge` only).
* RDS allowed classes: `db.t3` and `db.t4g` only.
* Bedrock provisioned throughput, fine-tuning, Route 53 domain registration, RIs, Savings Plans, and Marketplace purchases are **blocked**.
* Tag every created resource with `Owner=<your name>` and `Project=Akarashaks-Team`, keep CloudWatch retention to 3–7 days, and stop/delete idle resources after each session.
