# terraform test: the plan, with a simulated Azure. No account is needed
mock_provider "azurerm" {
  mock_resource "azurerm_resource_group" { defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg" } }
  mock_resource "azurerm_log_analytics_workspace" { defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.OperationalInsights/workspaces/log" } }
  mock_resource "azurerm_virtual_network" { defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v" } }
  mock_resource "azurerm_subnet" { defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/s" } }
  mock_resource "azurerm_network_security_group" { defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/networkSecurityGroups/n" } }
  mock_resource "azurerm_private_dns_zone" { defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/privateDnsZones/z" } }
  mock_resource "azurerm_kubernetes_cluster" { defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.ContainerService/managedClusters/c", oidc_issuer_url = "https://issuer.example/", private_fqdn = "c.private.example" } }
  mock_resource "azurerm_postgresql_flexible_server" { defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.DBforPostgreSQL/flexibleServers/p", fqdn = "p.postgres.database.azure.com" } }
  mock_resource "azurerm_key_vault" { defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.KeyVault/vaults/k" } }
  mock_resource "azurerm_user_assigned_identity" { defaults = { id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.ManagedIdentity/userAssignedIdentities/i", principal_id = "00000000-0000-0000-0000-000000000001", client_id = "00000000-0000-0000-0000-000000000002" } }
}

variables {
  subscription_id   = "00000000-0000-0000-0000-000000000000"
  tenant_id         = "00000000-0000-0000-0000-000000000003"
  administrator_id  = "00000000-0000-0000-0000-000000000004"
  owner_email       = "someone@example.org"
  database_location = "austriaeast"
}

run "nothing_but_the_website_is_on_the_internet" {
  assert {
    condition = (azurerm_kubernetes_cluster.main.private_cluster_enabled && !azurerm_kubernetes_cluster.main.private_cluster_public_fqdn_enabled &&
    !azurerm_postgresql_flexible_server.main.public_network_access_enabled && !azurerm_key_vault.main.public_network_access_enabled)
    error_message = "The cluster control, the database or the vault can be reached from the internet"
  }
  assert {
    condition = alltrue([for g in [azurerm_network_security_group.cluster, azurerm_network_security_group.links] :
    alltrue([for r in g.security_rule : r.source_address_prefix != "Internet" || r.access == "Deny" || r.destination_port_ranges == toset(["80", "443"])])])
    error_message = "Only the web may come in from the internet"
  }
}

run "no_password_exists" {
  assert {
    condition     = !azurerm_postgresql_flexible_server.main.authentication[0].password_auth_enabled && azurerm_kubernetes_cluster.main.local_account_disabled
    error_message = "A shared password or a shared administrator file is possible"
  }
}

run "the_website_is_not_an_administrator" {
  assert {
    condition     = azurerm_postgresql_flexible_server_active_directory_administrator.migrate.principal_name == "id-aerotrace-migrate"
    error_message = "Another identity administers the database"
  }
  assert {
    condition     = azurerm_role_assignment.lab_reads_keys.role_definition_name == "Key Vault Secrets User"
    error_message = "The website must read the keys and nothing more"
  }
  assert {
    condition     = azurerm_federated_identity_credential.program["lab"].subject == "system:serviceaccount:aerotrace:aerotrace-lab"
    error_message = "Azure would trust another program"
  }
}

run "the_network_rules_are_applied" {
  assert {
    condition     = azurerm_kubernetes_cluster.main.network_profile[0].network_policy == "cilium"
    error_message = "Without an engine, AKS ignores the network rules without saying so"
  }
}

run "it_fits_the_limit_of_a_student_account" { # 6 processors: the machines, and one more during an update
  assert {
    condition     = (azurerm_kubernetes_cluster.main.default_node_pool[0].node_count + 1) * 2 <= 6 && azurerm_kubernetes_cluster.main.default_node_pool[0].vm_size == "Standard_B2as_v2"
    error_message = "Updates would stop for lack of processors"
  }
}
