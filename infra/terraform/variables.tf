variable "aws_region" {
  description = "Primary AWS region (locked to ap-south-1 Mumbai per AUreka SCP & data localization)."
  type        = string
  default     = "ap-south-1"

  validation {
    condition     = var.aws_region == "ap-south-1"
    error_message = "AUreka SCP requires all regional resources to be deployed in ap-south-1 (Mumbai)."
  }
}

variable "project_name" {
  description = "Project tag value (per AUreka User Manual mandatory tagging)."
  type        = string
  default     = "Akarashaks-Team-AU-Vaani"
}

variable "owner_name" {
  description = "Owner tag value (per AUreka User Manual mandatory tagging)."
  type        = string
  default     = "Akarashak Mishra"
}

variable "environment" {
  description = "Deployment environment label (staging or production)."
  type        = string
  default     = "staging"

  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be 'staging' or 'production'."
  }
}

variable "name_prefix" {
  description = "Short lowercase prefix for AWS resource names."
  type        = string
  default     = "au-vaani"
}

variable "vpc_cidr" {
  description = "CIDR block for the AU Vaani VPC."
  type        = string
  default     = "10.0.0.0/16"
}

variable "ec2_instance_type" {
  description = "EC2 instance type (restricted to AUreka SCP allowed families: t2/t3/t3a/t4g)."
  type        = string
  default     = "t3.medium"

  validation {
    condition     = can(regex("^(t2|t3|t3a|t4g)\\.(micro|small|medium|large)$", var.ec2_instance_type))
    error_message = "ec2_instance_type must be an AUreka SCP-allowed burstable instance size."
  }
}

variable "rds_instance_class" {
  description = "RDS PostgreSQL class (restricted to AUreka SCP allowed classes: db.t3 / db.t4g)."
  type        = string
  default     = "db.t3.micro"

  validation {
    condition     = can(regex("^db\\.(t3|t4g)\\.(micro|small|medium)$", var.rds_instance_class))
    error_message = "rds_instance_class must be db.t3.* or db.t4g.* per AUreka SCP."
  }
}

variable "rds_allocated_storage_gb" {
  description = "RDS gp3 storage allocation in GB."
  type        = number
  default     = 20
}

variable "db_name" {
  description = "Initial PostgreSQL database name."
  type        = string
  default     = "au_vaani"
}

variable "db_username" {
  description = "Master PostgreSQL username."
  type        = string
  default     = "auv_admin"
}

variable "redis_node_type" {
  description = "ElastiCache Valkey node class."
  type        = string
  default     = "cache.t4g.micro"
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention in days (User Manual recommends 3-7 days)."
  type        = number
  default     = 7
}

variable "allowed_http_cidrs" {
  description = "CIDRs allowed to reach Nginx port 80/443 on the EC2 node."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "bedrock_model_id" {
  description = "India geographic Bedrock cross-region inference profile (ap-south-1 <-> ap-south-2)."
  type        = string
  default     = "in.anthropic.claude-haiku-4-5-20251001-v1:0"
}

variable "create_budget" {
  description = "Keep FALSE in the AUreka Searce sandbox (modifying/creating budgets is blocked by SCP)."
  type        = bool
  default     = false
}

variable "alert_email" {
  description = "Email for CloudWatch alarm / optional personal-account budget notifications."
  type        = string
  default     = ""
}
