# The public demo on Azure Container Apps. It scales to zero, so it costs nothing while nobody
# visits, and the monthly free allowance covers light use.
terraform {
  required_version = ">= 1.6"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.40" }
    random  = { source = "hashicorp/random", version = "~> 3.6" }
  }
  # The state holds secrets, and a Cloud Shell forgets its files: it lives in a private storage
  # account, made and named by site.sh
  backend "azurerm" {}
}

provider "azurerm" {
  features {}
  subscription_id                 = var.subscription_id
  resource_provider_registrations = "none" # site.sh turns on the five that are needed
}

locals {
  name = "aerotrace"
  host = "${local.name}.${azurerm_container_app_environment.main.default_domain}"
  # AEROTRACE_LLM_URL, AEROTRACE_LLM2_URL...: the second model takes over when the first fails
  models = { for i, m in var.models : i == 0 ? "AEROTRACE_LLM" : "AEROTRACE_LLM${i + 1}" => m }
  tags   = { project = "aerotrace", managed_by = "terraform" }
}

resource "azurerm_resource_group" "main" {
  name     = "rg-${local.name}"
  location = var.location
  tags     = local.tags
}

resource "azurerm_log_analytics_workspace" "main" {
  name                = "log-${local.name}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  retention_in_days   = 30
  daily_quota_gb      = 0.1 # a hard stop: logs cannot use up the student credit
  tags                = local.tags
}

resource "azurerm_container_app_environment" "main" {
  name                       = "env-${local.name}"
  resource_group_name        = azurerm_resource_group.main.name
  location                   = azurerm_resource_group.main.location
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id
  tags                       = local.tags
}

resource "random_password" "secret_key" {
  length  = 48
  special = false
}

resource "azurerm_container_app" "main" {
  name                         = local.name
  resource_group_name          = azurerm_resource_group.main.name
  container_app_environment_id = azurerm_container_app_environment.main.id
  revision_mode                = "Single"
  tags                         = local.tags

  secret {
    name  = "secret-key"
    value = random_password.secret_key.result
  }

  dynamic "secret" {
    for_each = nonsensitive(var.llm_key != "") ? [1] : []
    content {
      name  = "llm-key"
      value = var.llm_key
    }
  }

  ingress {
    external_enabled           = true
    allow_insecure_connections = false
    target_port                = 8080
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 0
    max_replicas = 1 # the demo keeps its data in the container, so a second copy would not share it

    container {
      name   = "lab"
      image  = var.image
      cpu    = 1 # the search models run here; the language model does not
      memory = "2Gi"

      dynamic "env" {
        for_each = merge({
          LAB_ENV                 = "production"
          LAB_DEMO                = "true"
          LAB_PUBLIC_URL          = "https://${local.host}"
          LAB_DATABASE_URL        = "sqlite:////tmp/lab.db"
          LAB_TRUST_PROXY         = "true"
          LAB_AI_CALLS_PER_DAY    = tostring(var.llm_calls_per_day)
          LAB_AI_CALLS_PER_PERSON = tostring(var.llm_calls_per_visitor)
          }, nonsensitive(var.llm_key == "") ? {} : merge([for name, m in local.models : {
            "${name}_URL"    = m.url
            "${name}_MODEL"  = m.model
            "${name}_EFFORT" = m.effort
        }]...))
        content {
          name  = env.key
          value = env.value
        }
      }
      env {
        name        = "LAB_SECRET_KEY"
        secret_name = "secret-key"
      }
      dynamic "env" {
        for_each = nonsensitive(var.llm_key != "") ? keys(local.models) : []
        content {
          name        = "${env.value}_KEY"
          secret_name = "llm-key"
        }
      }

      # The application refuses unknown host names, so the probes send a known one
      startup_probe {
        transport               = "HTTP"
        path                    = "/api/health"
        port                    = 8080
        interval_seconds        = 5
        failure_count_threshold = 20
        header {
          name  = "Host"
          value = local.host
        }
      }
      liveness_probe {
        transport        = "HTTP"
        path             = "/api/health"
        port             = 8080
        interval_seconds = 30
        header {
          name  = "Host"
          value = local.host
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].container[0].image] # GitHub Actions updates the image
  }
}

# An e-mail before the credit is gone
resource "azurerm_consumption_budget_resource_group" "main" {
  name              = "budget-${local.name}"
  resource_group_id = azurerm_resource_group.main.id
  amount            = var.monthly_budget
  time_grain        = "Monthly"
  time_period {
    start_date = var.budget_start
  }
  lifecycle {
    ignore_changes = [time_period] # a later month must not replace it
  }
  dynamic "notification" {
    for_each = [50, 90]
    content {
      operator       = "GreaterThan"
      threshold      = notification.value
      contact_emails = [var.alert_email]
    }
  }
}
