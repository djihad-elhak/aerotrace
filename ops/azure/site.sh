#!/usr/bin/env bash
# Puts the public site online, or updates it. Can be run again at any time.
#   bash ops/azure/site.sh            shows what it will create and asks before doing it
#   bash ops/azure/site.sh destroy    removes the site
set -euo pipefail
cd "$(dirname "$0")"
REPO=${GITHUB_REPO:-djihad-elhak/aerotrace}
IMAGE="ghcr.io/${REPO,,}"
say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
stop() { printf '\nSTOP: %s\n' "$*" >&2; exit 1; }
quiet() { az "$@" --only-show-errors; }

say "1/6  Account and image"
sub=$(quiet account show --query id -o tsv 2>/dev/null) || stop "Not signed in. Run: az login"
token=$(curl -fsS "https://ghcr.io/token?scope=repository:${IMAGE#ghcr.io/}:pull" | jq -r .token) || token=""
curl -fsS -o /dev/null -H "Authorization: Bearer $token" \
  -H "Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.manifest.v1+json" \
  "https://ghcr.io/v2/${IMAGE#ghcr.io/}/manifests/latest" 2>/dev/null \
  || stop "Azure cannot download $IMAGE. Make the package public: https://github.com/users/${REPO%%/*}/packages/container/${REPO##*/}/settings"
echo "The image is public."

say "2/6  Turning on the services (a few minutes the first time)"
for p in App OperationalInsights ManagedIdentity Storage Consumption; do
  quiet provider register -n "Microsoft.$p" >/dev/null
done
for p in Compute ContainerService Network DBforPostgreSQL KeyVault; do   # for the next step
  quiet provider register -n "Microsoft.$p" >/dev/null || true
done
for p in App OperationalInsights ManagedIdentity Storage Consumption; do
  until [ "$(quiet provider show -n "Microsoft.$p" --query registrationState -o tsv)" = Registered ]; do sleep 8; done
  echo "Microsoft.$p is on"
done

say "3/6  Region"
can=$(quiet provider show -n Microsoft.App --query "resourceTypes[?resourceType=='managedEnvironments'].locations[]" -o tsv | tr -d ' ' | tr '[:upper:]' '[:lower:]')
may=$(quiet policy assignment list --disable-scope-strict-match --query "[].parameters.*.value[]" -o tsv 2>/dev/null | tr '\t' '\n' | grep -E '^[a-z]+[a-z0-9]*$' | sort -u || true)
region=""
for r in ${REGION:-} germanywestcentral belgiumcentral austriaeast denmarkeast francecentral swedencentral $may; do
  grep -qx "$r" <<<"$can" && { [ -z "$may" ] || grep -qx "$r" <<<"$may"; } && { region=$r; break; }
done
[ -n "$region" ] || stop "No region is both allowed for this account and able to run the site."
echo "$region"

say "4/6  A private place for the Terraform state"
group=rg-aerotrace-state
store="aerotrace$(printf %s "$sub" | sha256sum | cut -c1-12)"
[ "$(quiet group exists -n $group)" = true ] || quiet group create -n $group -l "$region" >/dev/null
if ! quiet storage account show -g $group -n "$store" >/dev/null 2>&1; then
  quiet storage account create -g $group -n "$store" -l "$region" --sku Standard_LRS --https-only true \
    --min-tls-version TLS1_2 --allow-blob-public-access false >/dev/null
  quiet storage account blob-service-properties update -g $group -n "$store" --enable-versioning true >/dev/null
fi
key=$(quiet storage account keys list -g $group -n "$store" --query '[0].value' -o tsv)
AZURE_STORAGE_KEY=$key quiet storage container create -n tfstate --account-name "$store" >/dev/null
export ARM_ACCESS_KEY=$key
terraform init -input=false -reconfigure -backend-config="storage_account_name=$store" \
  -backend-config="container_name=tfstate" -backend-config="key=site.tfstate" >/tmp/init.log 2>&1 \
  || { cat /tmp/init.log; stop "terraform init failed"; }
echo "Ready."

say "5/6  Your answers"
old=$(terraform output -raw alert_email 2>/dev/null) || old=""
if [ "${1:-}" = destroy ]; then email=${old:-nobody@example.org}
elif [ -n "$old" ]; then email=$old; echo "Budget alerts keep going to the same address."
else read -rp "E-mail for the budget alerts: " email; [[ $email == *@*.* ]] || stop "This is not an e-mail address."; fi
ids=$(curl -fsS "https://api.github.com/repos/$REPO") || stop "GitHub does not answer. Try again in a minute."
new=$(jq -r '.created_at > "2026-07-15"' <<<"$ids")
{
  echo "subscription_id   = \"$sub\""
  echo "location          = \"$region\""
  echo "image             = \"$IMAGE:latest\""
  echo "github_repository = \"$REPO\""
  [ "$new" = true ] && jq -r '"github_ids        = { owner = \"\(.owner.id)\", repository = \"\(.id)\" }"' <<<"$ids"
  echo "alert_email       = \"$email\""
  echo "budget_start      = \"$(date -u +%Y-%m-01)T00:00:00Z\""
} > terraform.tfvars
if [ "${1:-}" = destroy ]; then exec terraform destroy; fi
echo "Paste your Groq key. Nothing shows while you paste. Press Enter alone for a site without written answers."
read -rsp "Key: " TF_VAR_llm_key; echo
TF_VAR_llm_key=${TF_VAR_llm_key//[[:space:]]/}
if [ -n "$TF_VAR_llm_key" ]; then
  code=$(curl -s -o /dev/null -w '%{http_code}' -H @- https://api.groq.com/openai/v1/models <<<"Authorization: Bearer $TF_VAR_llm_key") || code=000
  [ "$code" = 200 ] || stop "Groq refuses this key (code $code). Make a new one, then run this script again."
  echo "Groq accepts the key."
fi
export TF_VAR_llm_key

say "6/6  What will be created. Type yes to accept"
terraform apply -input=true

url=$(terraform output -raw url)
say "Waiting for $url"
for _ in $(seq 40); do
  health=$(curl -fsS --max-time 20 "$url/api/health" 2>/dev/null) || health=""
  [[ $health == *'"demo":true'* ]] && { ok=1; break; }
  sleep 8
done
[ "${ok:-}" = 1 ] && echo "The site is online." || echo "The site does not answer yet. Send this whole output."
say "Copy these 4 lines"
terraform output -json github_variables | jq -r 'to_entries[] | "\(.key)=\(.value)"'
