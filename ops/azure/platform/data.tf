resource "azurerm_postgresql_flexible_server" "main" {
  name                          = "pg-aerotrace-${local.id}"
  resource_group_name           = azurerm_resource_group.main.name
  location                      = var.database_location
  version                       = "16"
  sku_name                      = "B_Standard_B1ms"
  storage_mb                    = 32768
  backup_retention_days         = 7
  public_network_access_enabled = false
  tags                          = local.tags
  authentication { # no password exists, so none can leak
    active_directory_auth_enabled = true
    password_auth_enabled         = false
    tenant_id                     = var.tenant_id
  }
  lifecycle { ignore_changes = [zone] }
}

# The program that updates the structure is the only administrator. It runs for a few seconds
resource "azurerm_postgresql_flexible_server_active_directory_administrator" "migrate" {
  server_name         = azurerm_postgresql_flexible_server.main.name
  resource_group_name = azurerm_resource_group.main.name
  tenant_id           = var.tenant_id
  object_id           = azurerm_user_assigned_identity.program["migrate"].principal_id
  principal_name      = azurerm_user_assigned_identity.program["migrate"].name
  principal_type      = "ServicePrincipal"
}

resource "azurerm_key_vault" "main" {
  name                          = "kv-aerotrace-${local.id}"
  resource_group_name           = azurerm_resource_group.main.name
  location                      = azurerm_resource_group.main.location
  tenant_id                     = var.tenant_id
  sku_name                      = "standard"
  enable_rbac_authorization     = true
  public_network_access_enabled = false
  soft_delete_retention_days    = 7
  purge_protection_enabled      = false # true would keep the name of a deleted test vault busy for days
  tags                          = local.tags
  network_acls {
    default_action = "Deny"
    bypass         = "None"
  }
}

# The website may read the keys, not change them. platform.sh writes them, and they never pass
# through Terraform, whose state would keep a copy
resource "azurerm_role_assignment" "lab_reads_keys" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.program["lab"].principal_id
  principal_type       = "ServicePrincipal"
}
