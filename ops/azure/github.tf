# GitHub Actions signs in with a short-lived token (OpenID Connect). No Azure password is stored
# in GitHub, only this branch of this repository is accepted, and it can only touch this group.
locals {
  # Repositories created after 15 July 2026 are named with their permanent numbers, so that nobody
  # can take over an abandoned name: repo:owner@123/name@456
  owner_and_name = split("/", var.github_repository)
  github_subject = (var.github_ids == null ? "repo:${var.github_repository}:ref:refs/heads/main" :
  "repo:${local.owner_and_name[0]}@${var.github_ids.owner}/${local.owner_and_name[1]}@${var.github_ids.repository}:ref:refs/heads/main")
}

resource "azurerm_user_assigned_identity" "github" {
  name                = "id-${local.name}-github"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  tags                = local.tags
}

resource "azurerm_federated_identity_credential" "github" {
  name                = "github-main"
  resource_group_name = azurerm_resource_group.main.name
  parent_id           = azurerm_user_assigned_identity.github.id
  audience            = ["api://AzureADTokenExchange"]
  issuer              = "https://token.actions.githubusercontent.com"
  subject             = local.github_subject
}

resource "azurerm_role_assignment" "github" {
  scope                = azurerm_resource_group.main.id
  role_definition_name = "Contributor"
  principal_id         = azurerm_user_assigned_identity.github.principal_id
}
