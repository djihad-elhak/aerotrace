#!/usr/bin/env bash
# What can this Azure account do? Reads only: it creates, changes and buys nothing.
#   bash ops/azure/check.sh        in Azure Cloud Shell, or anywhere after "az login"
# The answer holds no key, e-mail address or subscription number, so it can be shared.
set -uo pipefail
ask() { az "$@" --only-show-errors 2>/dev/null; }
sub=$(ask account show --query id -o tsv) || true
[ -n "${sub:-}" ] || { echo "Not signed in. Run: az login"; exit 1; }

echo "== Subscription"
ask rest --method get --url "https://management.azure.com/subscriptions/$sub?api-version=2022-12-01" \
  --query "{offer:subscriptionPolicies.quotaId, spendingLimit:subscriptionPolicies.spendingLimit, state:state}" -o tsv
me=$(ask ad signed-in-user show --query id -o tsv)
echo "Roles: $(ask role assignment list --assignee "${me:-none}" --include-inherited --include-groups --query "[].roleDefinitionName" -o tsv | sort -u | paste -sd, - || true)"

echo "== Regions allowed by policy (empty: no limit found)"
regions=$(ask policy assignment list --disable-scope-strict-match \
  --query "[].parameters.*.value[]" -o tsv | tr '\t' '\n' | grep -E '^[a-z]+[a-z0-9]*$' | sort -u | paste -sd' ' -)
echo "${regions:-none}"

echo "== Processors: used / limit (total regional, B series, D series)"
for r in ${regions:-francecentral swedencentral westeurope northeurope}; do
  echo "$r: $(ask vm list-usage --location "$r" \
    --query "[?name.value=='cores' || name.value=='standardBSFamily' || name.value=='standardBasv2Family' || name.value=='standardBsv2Family' || name.value=='standardDSv5Family' || name.value=='standardDASv5Family'].join('', [name.value,' ',to_string(currentValue),'/',to_string(limit)])" -o tsv | paste -sd';' -)"
  echo "   sizes: $(ask vm list-skus --location "$r" --resource-type virtualMachines --size Standard_B \
    --query "[?length(restrictions)==\`0\`].name" -o tsv | grep -E '_B(2s|2ms|4ms|2s_v2|4s_v2|2as_v2|4as_v2)$' | sort -u | paste -sd' ' -)"
done

echo "== Services (Registered, or can be turned on)"
for p in App ContainerService DBforPostgreSQL KeyVault OperationalInsights Network ManagedIdentity; do
  echo "Microsoft.$p: $(ask provider show -n "Microsoft.$p" --query registrationState -o tsv)"
done

echo "== Company login"
echo "Can create an application: $(ask rest --method get --url https://graph.microsoft.com/v1.0/policies/authorizationPolicy \
  --query defaultUserRolePermissions.allowedToCreateApps -o tsv || echo unknown)"
echo "Tools: terraform $(terraform version 2>/dev/null | head -1 | awk '{print $2}'), kubectl $(command -v kubectl >/dev/null && echo yes || echo no), helm $(command -v helm >/dev/null && echo yes || echo no)"
