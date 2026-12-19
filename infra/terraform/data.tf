# PostgreSQL-only persistent layer (ADR-004: bank data, rates, pgvector KB, trigger-immutable audit & escalations)
# + ElastiCache Valkey/Redis (ephemeral auth FSM, atomic Lua OTP/confirmation tokens, active entity slots)

resource "aws_db_subnet_group" "postgres" {
  name       = "${var.name_prefix}-pg-subnets"
  subnet_ids = [aws_subnet.private_data_a.id, aws_subnet.private_data_b.id]
}

resource "aws_db_instance" "postgres" {
  identifier                 = "${var.name_prefix}-${var.environment}-pg"
  engine                     = "postgres"
  engine_version             = "16"
  instance_class             = var.rds_instance_class
  allocated_storage          = var.rds_allocated_storage_gb
  storage_type               = "gp3"
  storage_encrypted          = true
  kms_key_id                 = aws_kms_key.main.arn
  db_name                    = var.db_name
  username                   = var.db_username
  password                   = random_password.db_password.result
  db_subnet_group_name       = aws_db_subnet_group.postgres.name
  vpc_security_group_ids     = [aws_security_group.rds.id]
  publicly_accessible        = false
  multi_az                   = false
  backup_retention_period    = 1
  skip_final_snapshot        = true
  deletion_protection        = false
  auto_minor_version_upgrade = true
}

resource "aws_elasticache_subnet_group" "valkey" {
  name       = "${var.name_prefix}-valkey-subnets"
  subnet_ids = [aws_subnet.private_data_a.id, aws_subnet.private_data_b.id]
}

resource "aws_elasticache_replication_group" "valkey" {
  replication_group_id       = "${var.name_prefix}-${var.environment}-valkey"
  description                = "AU Vaani ephemeral Auth FSM & atomic Lua confirmation store"
  engine                     = "valkey"
  node_type                  = var.redis_node_type
  num_cache_clusters         = 1
  port                       = 6379
  subnet_group_name          = aws_elasticache_subnet_group.valkey.name
  security_group_ids         = [aws_security_group.redis.id]
  at_rest_encryption_enabled = true
  kms_key_id                 = aws_kms_key.main.arn
  transit_encryption_enabled = true
  auth_token                 = random_password.redis_auth_token.result
  automatic_failover_enabled = false
}

# Private S3 bucket for KB docs, sample audio, and encrypted audit JSONL archives (>= 365d DPDP Rule 6)
resource "aws_s3_bucket" "assets" {
  bucket        = "${var.name_prefix}-assets-${data.aws_caller_identity.current.account_id}"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "assets" {
  bucket                  = aws_s3_bucket.assets.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "assets" {
  bucket = aws_s3_bucket.assets.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.main.arn
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "assets" {
  bucket = aws_s3_bucket.assets.id
  rule {
    id     = "audit-archive-glacier"
    status = "Enabled"
    filter {
      prefix = "audit-archives/"
    }
    transition {
      days          = 90
      storage_class = "GLACIER_IR"
    }
    expiration {
      days = 400
    }
  }
}
