output "url" { value = "https://${local.host}" }
output "group" { value = azurerm_resource_group.main.name }
output "cluster" { value = azurerm_kubernetes_cluster.main.name }
output "cluster_address" { value = azurerm_kubernetes_cluster.main.private_fqdn }
output "vault_id" { value = azurerm_key_vault.main.id }
output "vault" { value = azurerm_key_vault.main.name }
output "database" { value = azurerm_postgresql_flexible_server.main.name }
output "database_host" { value = azurerm_postgresql_flexible_server.main.fqdn }
output "owner_email" { value = var.owner_email }
output "database_location" { value = var.database_location }

output "chart_values" { # nothing secret: names, addresses and identifiers
  value = {
    host    = local.host
    ingress = { enabled = false }
    answers = { enabled = false }
    proxy   = { enabled = true, dnsLabel = "aerotrace-${local.id}" }
    azure = {
      enabled         = true
      tenantId        = var.tenant_id
      vault           = azurerm_key_vault.main.name
      databaseHost    = azurerm_postgresql_flexible_server.main.fqdn
      endpoints       = azurerm_subnet.links.address_prefixes[0]
      labClientId     = azurerm_user_assigned_identity.program["lab"].client_id
      labObjectId     = azurerm_user_assigned_identity.program["lab"].principal_id
      labRole         = azurerm_user_assigned_identity.program["lab"].name
      migrateClientId = azurerm_user_assigned_identity.program["migrate"].client_id
      migrateRole     = azurerm_user_assigned_identity.program["migrate"].name
      owner           = var.owner_email
    }
  }
}
