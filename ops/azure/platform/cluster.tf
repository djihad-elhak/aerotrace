resource "azurerm_user_assigned_identity" "cluster" {
  name                = "id-aerotrace-cluster"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  tags                = local.tags
}

resource "azurerm_role_assignment" "cluster_network" { # to attach its machines and its public address
  scope                = azurerm_subnet.cluster.id
  role_definition_name = "Network Contributor"
  principal_id         = azurerm_user_assigned_identity.cluster.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_kubernetes_cluster" "main" {
  name                = "aks-aerotrace"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  dns_prefix          = "aerotrace-${local.id}"
  sku_tier            = "Free" # no promise on availability. "Standard" gives one, for a price
  tags                = local.tags

  # Its control has no address on the internet
  private_cluster_enabled             = true
  private_dns_zone_id                 = "System"
  private_cluster_public_fqdn_enabled = false

  # People sign in with their Microsoft account, and Azure decides what each may do. No shared
  # administrator file exists
  local_account_disabled            = true
  role_based_access_control_enabled = true
  azure_active_directory_role_based_access_control {
    azure_rbac_enabled = true
    tenant_id          = var.tenant_id
  }

  # Programs sign in as themselves, without a password
  oidc_issuer_enabled       = true
  workload_identity_enabled = true

  automatic_upgrade_channel = "patch"
  node_os_upgrade_channel   = "NodeImage"

  default_node_pool {
    name                        = "main"
    vm_size                     = var.machine
    node_count                  = 2 # one can stop: the website runs on both
    vnet_subnet_id              = azurerm_subnet.cluster.id
    os_disk_size_gb             = 64
    temporary_name_for_rotation = "spare"
    upgrade_settings { max_surge = "1" } # needs 2 more processors for a moment: 6 in all, the limit of the account
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.cluster.id]
  }

  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_data_plane  = "cilium" # applies the network rules. AKS ignores them without an engine
    network_policy      = "cilium"
    pod_cidr            = "10.44.0.0/16"
    service_cidr        = "10.41.0.0/16"
    dns_service_ip      = "10.41.0.10"
  }

  key_vault_secrets_provider { secret_rotation_enabled = true }

  depends_on = [azurerm_role_assignment.cluster_network, azurerm_subnet_network_security_group_association.cluster]
}

resource "azurerm_role_assignment" "administrator" {
  scope                = azurerm_kubernetes_cluster.main.id
  role_definition_name = "Azure Kubernetes Service RBAC Cluster Admin"
  principal_id         = var.administrator_id
}

# Two programs, two identities. Azure trusts them only when they come from this cluster, this
# namespace and this service account
resource "azurerm_user_assigned_identity" "program" {
  for_each            = toset(["lab", "migrate"])
  name                = "id-aerotrace-${each.key}"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  tags                = local.tags
}

resource "azurerm_federated_identity_credential" "program" {
  for_each            = azurerm_user_assigned_identity.program
  name                = each.key
  resource_group_name = azurerm_resource_group.main.name
  parent_id           = each.value.id
  audience            = ["api://AzureADTokenExchange"]
  issuer              = azurerm_kubernetes_cluster.main.oidc_issuer_url
  subject             = "system:serviceaccount:aerotrace:aerotrace-${each.key}"
}
