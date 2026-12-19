# CloudWatch Logs (7-day retention per User Manual), latency alarms, and optional personal-account budget

resource "aws_cloudwatch_log_group" "app" {
  name              = "/au-vaani/${var.environment}/backend"
  retention_in_days = var.log_retention_days
}

resource "aws_cloudwatch_metric_alarm" "ttfa_high" {
  alarm_name          = "${var.name_prefix}-${var.environment}-ttfa-p95-high"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "E2E_TTFA_ms"
  namespace           = "AUVaani/Voice"
  period              = 300
  extended_statistic  = "p95"
  threshold           = 1800
  treat_missing_data  = "notBreaching"
  alarm_description   = "End-to-end TTFA p95 exceeded 1,800 ms target ceiling"

  dimensions = {
    ProviderStack = "aws"
  }
}

resource "aws_cloudwatch_metric_alarm" "tool_latency_high" {
  alarm_name          = "${var.name_prefix}-${var.environment}-tool-p95-high"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "ToolExecLatency_ms"
  namespace           = "AUVaani/Voice"
  period              = 300
  extended_statistic  = "p95"
  threshold           = 150
  treat_missing_data  = "notBreaching"
  alarm_description   = "Internal PolicyGateway + PostgreSQL tool p95 exceeded 150 ms"

  dimensions = {
    ProviderStack = "aws"
  }
}

# Disabled by default because AUreka Searce sandbox SCP blocks creating/editing Team-Budget-100USD
resource "aws_budgets_budget" "personal_guard" {
  count        = var.create_budget && var.alert_email != "" ? 1 : 0
  name         = "${var.name_prefix}-monthly-guard"
  budget_type  = "COST"
  limit_amount = "50"
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }
}
