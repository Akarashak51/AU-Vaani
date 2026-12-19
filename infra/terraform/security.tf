# KMS CMK, Security Groups (NO SSH port 22), Secrets Manager, and IAM Instance Role (NO IAM users/keys)

resource "aws_kms_key" "main" {
  description             = "AU Vaani envelope encryption key (RDS, ElastiCache, S3, Secrets)"
  deletion_window_in_days = 7
  enable_key_rotation     = true
}

resource "aws_kms_alias" "main" {
  name          = "alias/${var.name_prefix}-${var.environment}"
  target_key_id = aws_kms_key.main.key_id
}

resource "aws_security_group" "app" {
  name        = "${var.name_prefix}-app-sg"
  description = "Hardened EC2 app SG (HTTP/HTTPS only; SSH port 22 disabled - use SSM Session Manager)"
  vpc_id      = aws_vpc.main.id

  ingress {
    description = "HTTP (Nginx / redirect)"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = var.allowed_http_cidrs
  }

  ingress {
    description = "HTTPS / WSS (TLS 1.3)"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = var.allowed_http_cidrs
  }

  egress {
    description = "Allow outbound HTTPS to AWS APIs (Bedrock, Transcribe, Polly, ECR, SSM) and VPC data"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "${var.name_prefix}-app-sg"
  }
}

resource "aws_security_group" "rds" {
  name        = "${var.name_prefix}-rds-sg"
  description = "PostgreSQL 16 + pgvector — inbound strictly from app-sg only"
  vpc_id      = aws_vpc.main.id

  ingress {
    description     = "PostgreSQL from EC2 app"
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
  }

  tags = {
    Name = "${var.name_prefix}-rds-sg"
  }
}

resource "aws_security_group" "redis" {
  name        = "${var.name_prefix}-redis-sg"
  description = "ElastiCache Valkey (TLS) — inbound strictly from app-sg only"
  vpc_id      = aws_vpc.main.id

  ingress {
    description     = "Valkey/Redis TLS from EC2 app"
    from_port       = 6379
    to_port         = 6379
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
  }

  tags = {
    Name = "${var.name_prefix}-redis-sg"
  }
}

resource "random_password" "db_password" {
  length  = 24
  special = false
}

resource "random_password" "redis_auth_token" {
  length  = 32
  special = false
}

resource "random_id" "server_pepper" {
  byte_length = 32
}

resource "random_password" "ws_jwt_secret" {
  length  = 40
  special = false
}

resource "random_password" "supervisor_token" {
  length  = 28
  special = false
}

resource "random_password" "admin_token" {
  length  = 28
  special = false
}

resource "aws_secretsmanager_secret" "app_secrets" {
  name                    = "${var.name_prefix}/${var.environment}/app-secrets"
  kms_key_id              = aws_kms_key.main.arn
  recovery_window_in_days = 0
}

resource "aws_secretsmanager_secret_version" "app_secrets" {
  secret_id = aws_secretsmanager_secret.app_secrets.id
  secret_string = jsonencode({
    DATABASE_URL          = "postgresql+asyncpg://${var.db_username}:${random_password.db_password.result}@${aws_db_instance.postgres.endpoint}/${var.db_name}?ssl=require"
    REDIS_URL             = "rediss://:${random_password.redis_auth_token.result}@${aws_elasticache_replication_group.valkey.primary_endpoint_address}:6379/0"
    SERVER_PEPPER_HEX     = random_id.server_pepper.hex
    WS_JWT_SECRET         = random_password.ws_jwt_secret.result
    DEMO_SUPERVISOR_TOKEN = random_password.supervisor_token.result
    DEMO_ADMIN_TOKEN      = random_password.admin_token.result
    BEDROCK_MODEL_ID      = var.bedrock_model_id
    POLLY_VOICE_ID        = "Kajal"
    AWS_REGION            = var.aws_region
    PROVIDER_STACK        = "aws"
    APP_ENV               = var.environment
    S3_ASSETS_BUCKET      = aws_s3_bucket.assets.bucket
    INTEGRATION_MODE      = "SIMULATED_MOCK_BANK"
  })
}

resource "aws_iam_role" "ec2_app" {
  name = "${var.name_prefix}-${var.environment}-ec2-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "ec2.amazonaws.com" }
        Action    = "sts:AssumeRole"
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "ssm_core" {
  role       = aws_iam_role.ec2_app.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy_attachment" "ecr_readonly" {
  role       = aws_iam_role.ec2_app.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryReadOnly"
}

resource "aws_iam_role_policy" "app_least_privilege" {
  name = "${var.name_prefix}-least-privilege"
  role = aws_iam_role.ec2_app.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "SecretsReadScoped"
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = [aws_secretsmanager_secret.app_secrets.arn]
      },
      {
        Sid      = "KMSScoped"
        Effect   = "Allow"
        Action   = ["kms:Decrypt", "kms:Encrypt", "kms:GenerateDataKey"]
        Resource = [aws_kms_key.main.arn]
      },
      {
        Sid      = "S3AssetsScoped"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:ListBucket"]
        Resource = [aws_s3_bucket.assets.arn, "${aws_s3_bucket.assets.arn}/*"]
      },
      {
        Sid    = "AWSSpeechAndBedrockIndiaOnly"
        Effect = "Allow"
        Action = [
          "transcribe:StartStreamTranscription",
          "polly:SynthesizeSpeech",
          "bedrock:InvokeModel",
          "bedrock:InvokeModelWithResponseStream",
          "bedrock:ApplyGuardrail"
        ]
        Resource = "*"
        Condition = {
          StringEquals = {
            "aws:RequestedRegion" = ["ap-south-1", "ap-south-2"]
          }
        }
      },
      {
        Sid      = "CloudWatchLogsAndMetrics"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents", "cloudwatch:PutMetricData"]
        Resource = "*"
      }
    ]
  })
}

resource "aws_iam_instance_profile" "ec2_app" {
  name = "${var.name_prefix}-${var.environment}-profile"
  role = aws_iam_role.ec2_app.name
}
