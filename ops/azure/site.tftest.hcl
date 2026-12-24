# terraform test: the plan, with a simulated Azure. No account is needed
mock_provider "azurerm" {
  mock_resource "azurerm_resource_group" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aerotrace" }
  }
  mock_resource "azurerm_log_analytics_workspace" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aerotrace/providers/Microsoft.OperationalInsights/workspaces/log" }
  }
  mock_resource "azurerm_container_app_environment" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aerotrace/providers/Microsoft.App/managedEnvironments/env", default_domain = "example.azurecontainerapps.io" }
  }
  mock_resource "azurerm_user_assigned_identity" {
    defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aerotrace/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id", principal_id = "00000000-0000-0000-0000-000000000001" }
  }
}

variables {
  subscription_id   = "00000000-0000-0000-0000-000000000000"
  image             = "ghcr.io/someone/aerotrace:latest"
  github_repository = "someone/aerotrace"
  alert_email       = "someone@example.org"
}

run "a_new_repository_is_trusted_by_its_numbers" {
  variables { github_ids = { owner = "12", repository = "34" } }
  assert {
    condition     = azurerm_federated_identity_credential.github.subject == "repo:someone@12/aerotrace@34:ref:refs/heads/main"
    error_message = "GitHub would be refused by Azure"
  }
}

run "an_old_repository_is_trusted_by_its_name" {
  assert {
    condition     = azurerm_federated_identity_credential.github.subject == "repo:someone/aerotrace:ref:refs/heads/main"
    error_message = "GitHub would be refused by Azure"
  }
}

run "without_a_key_the_site_has_no_model" {
  assert {
    condition     = length(azurerm_container_app.main.secret) == 1 && !strcontains(jsonencode(azurerm_container_app.main.template), "AEROTRACE_LLM")
    error_message = "A model is configured without a key"
  }
}

run "the_key_is_a_secret_and_not_a_plain_setting" {
  variables { llm_key = "not-a-real-key" }
  assert {
    condition     = length(azurerm_container_app.main.secret) == 2 && !strcontains(jsonencode(azurerm_container_app.main.template), "not-a-real-key")
    error_message = "The key can be read in the settings"
  }
  assert {
    condition     = azurerm_container_app.main.ingress[0].allow_insecure_connections == false && azurerm_container_app.main.template[0].max_replicas == 1
    error_message = "The site must use HTTPS and a single copy"
  }
}
