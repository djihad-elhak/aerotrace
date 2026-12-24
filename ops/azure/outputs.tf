output "url" {
  value = "https://${local.host}"
}

output "github_variables" {
  description = "Copy these to GitHub: Settings > Secrets and variables > Actions > Variables"
  value = {
    AZURE_CLIENT_ID       = azurerm_user_assigned_identity.github.client_id
    AZURE_TENANT_ID       = azurerm_user_assigned_identity.github.tenant_id
    AZURE_SUBSCRIPTION_ID = var.subscription_id
    APP_URL               = "https://${local.host}"
  }
}

output "alert_email" {
  value = var.alert_email
}
