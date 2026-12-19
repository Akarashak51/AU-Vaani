output "vpc_id" {
  value = aws_vpc.main.id
}

output "ec2_instance_id" {
  value = aws_instance.app.id
}

output "ec2_public_ip" {
  value = aws_instance.app.public_ip
}

output "ssm_connect_command" {
  value = "aws ssm start-session --target ${aws_instance.app.id} --region ${var.aws_region}"
}

output "rds_identifier" {
  value = aws_db_instance.postgres.identifier
}

output "rds_endpoint" {
  value = aws_db_instance.postgres.endpoint
}

output "valkey_primary_endpoint" {
  value = aws_elasticache_replication_group.valkey.primary_endpoint_address
}

output "ecr_backend_url" {
  value = aws_ecr_repository.backend.repository_url
}

output "ecr_frontend_url" {
  value = aws_ecr_repository.frontend.repository_url
}

output "assets_bucket_name" {
  value = aws_s3_bucket.assets.bucket
}

output "ui_bucket_name" {
  value = aws_s3_bucket.ui.bucket
}

output "cloudfront_domain_name" {
  value = aws_cloudfront_distribution.ui.domain_name
}

output "secrets_manager_secret_id" {
  value = aws_secretsmanager_secret.app_secrets.name
}

output "stop_env_command" {
  value = "./infra/scripts/stop_env.sh ${aws_instance.app.id} ${aws_db_instance.postgres.identifier} ${var.aws_region}"
}
