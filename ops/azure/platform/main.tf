# The secure platform: a private Kubernetes cluster, a private database and a private vault.
# Made for tests and demonstrations: platform.sh builds it, proves it and deletes it.
#
#   internet -> Caddy (HTTPS) -> website -> private links -> PostgreSQL, Key Vault
#
# It costs money while it exists, unlike the public demo in the folder above.
terraform {
  required_version = ">= 1.6"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.40" }
    random  = { source = "hashicorp/random", version = "~> 3.6" }
  }
  backend "azurerm" {} # the same private storage as the public demo, another file
}

provider "azurerm" {
  features {
    # Everything here is made to be deleted, the vault included
    key_vault { purge_soft_delete_on_destroy = true }
    resource_group { prevent_deletion_if_contains_resources = false }
  }
  subscription_id                 = var.subscription_id
  resource_provider_registrations = "none"
}

resource "random_string" "suffix" { # some names must be unique in the whole of Azure
  length  = 6
  upper   = false
  special = false
}

locals {
  id   = random_string.suffix.result
  tags = { project = "aerotrace", part = "platform", managed_by = "terraform" }
  host = "aerotrace-${local.id}.${var.location}.cloudapp.azure.com"
}

resource "azurerm_resource_group" "main" {
  name     = "rg-aerotrace-platform"
  location = var.location
  tags     = local.tags
}

# Who did what: orders given to the cluster, keys read from the vault, connections to the database
resource "azurerm_log_analytics_workspace" "main" {
  name                = "log-aerotrace-platform"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  retention_in_days   = 30
  daily_quota_gb      = 0.5
  tags                = local.tags
}

resource "azurerm_monitor_diagnostic_setting" "main" {
  for_each = {
    cluster  = { target = azurerm_kubernetes_cluster.main.id, log = "kube-audit-admin" }
    vault    = { target = azurerm_key_vault.main.id, log = "AuditEvent" }
    database = { target = azurerm_postgresql_flexible_server.main.id, log = "PostgreSQLLogs" }
  }
  name                       = "to-logs"
  target_resource_id         = each.value.target
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id
  enabled_log { category = each.value.log }
  lifecycle { ignore_changes = [enabled_metric, metric] }
}

resource "azurerm_consumption_budget_resource_group" "main" {
  name              = "budget-aerotrace-platform"
  resource_group_id = azurerm_resource_group.main.id
  amount            = var.budget
  time_grain        = "Monthly"
  time_period { start_date = var.budget_start }
  lifecycle { ignore_changes = [time_period] }
  dynamic "notification" {
    for_each = [25, 50, 90]
    content {
      operator       = "GreaterThan"
      threshold      = notification.value
      contact_emails = [var.owner_email]
    }
  }
}
