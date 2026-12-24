#!/usr/bin/env bash
# The secure platform on Azure, from nothing to a proved website, and back to nothing.
#   bash ops/azure/platform/platform.sh check    is everything ready? Creates nothing, costs nothing
#   bash ops/azure/platform/platform.sh up       builds it, or continues after a stop
#   bash ops/azure/platform/platform.sh prove    attacks it and prints what was refused
#   bash ops/azure/platform/platform.sh down     deletes everything: the cost stops
# shellcheck disable=SC2015  # "line" and "say" never fail, so A && B || C is safe
set -euo pipefail
cd "$(dirname "$0")"
REPO=${GITHUB_REPO:-djihad-elhak/aerotrace}
IMAGE=${IMAGE:-ghcr.io/${REPO,,}:latest}
LOCATION=${REGION:-denmarkeast} MACHINE=Standard_B2as_v2 GROUP=rg-aerotrace-platform
say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
stop() { printf '\nSTOP: %s\n' "$*" >&2; exit 1; }
quiet() { az "$@" --only-show-errors; }
out() { terraform output -raw "$1"; }

sub=$(quiet account show --query id -o tsv 2>/dev/null) || stop "Not signed in. Run: az login"
tenant=$(quiet account show --query tenantId -o tsv)

state() { # the storage account that site.sh made
  local store key
  store="aerotrace$(printf %s "$sub" | sha256sum | cut -c1-12)"
  key=$(quiet storage account keys list -g rg-aerotrace-state -n "$store" --query '[0].value' -o tsv 2>/dev/null) \
    || stop "The private storage is missing. Run this first: bash ops/azure/site.sh"
  export ARM_ACCESS_KEY=$key
  terraform init -input=false -reconfigure -backend-config="storage_account_name=$store" \
    -backend-config="container_name=tfstate" -backend-config="key=platform.tfstate" >/tmp/init.log 2>&1 \
    || { cat /tmp/init.log; stop "terraform init failed"; }
}

# The control of the cluster has no public address: orders go through Azure, which checks who asks
# and writes it down. This gives back what the order printed, and its result
order() {
  local answer code
  answer=$(quiet aks command invoke -g "$GROUP" -n "$(out cluster)" --command "$1" "${@:2}" -o json) || return 1
  jq -r '.logs // empty' <<<"$answer"
  code=$(jq -r '.exitCode // 1' <<<"$answer")
  [ "$code" = 0 ]
}

signed_in_for_the_cluster() { # Cloud Shell's own sign-in is not accepted by the cluster
  az account get-access-token --resource 6dae42f8-4368-4678-94ff-3960e28e3630 >/dev/null 2>&1 \
    || stop "Azure wants you to sign in once more. Run: az login    then this command again."
}

find_database_region() {
  local r answer
  for r in ${DATABASE_REGION:-} "$LOCATION" austriaeast belgiumcentral germanywestcentral; do
    answer=$(quiet postgres flexible-server list-skus -l "$r" -o json 2>/dev/null) || continue
    grep -qi 'standard_b1ms' <<<"$answer" || continue
    grep -qiE 'restricted in this region|"restricted": *"Enabled"' <<<"$answer" && continue
    echo "$r"; return
  done
  return 1
}

check() {
  say "Is everything ready?"
  local bad=0 used limit
  signed_in_for_the_cluster; echo "ok    sign-in"
  for p in ContainerService DBforPostgreSQL KeyVault Network ManagedIdentity OperationalInsights Insights; do
    [ "$(quiet provider show -n "Microsoft.$p" --query registrationState -o tsv)" = Registered ] && continue
    quiet provider register -n "Microsoft.$p" --wait
  done
  echo "ok    services"
  if [ "$(quiet group exists -n "$GROUP")" = true ]; then echo "ok    processors (the platform already exists)"; else
    read -r used limit < <(quiet vm list-usage -l "$LOCATION" --query "[?name.value=='cores'].[currentValue,limit]" -o tsv)
    if [ $((limit - used)) -ge 4 ]; then echo "ok    processors: 4 of the $((limit - used)) that are free"; else echo "NO    processors: 4 are needed, $((limit - used)) are free"; bad=1; fi
  fi
  if [ -n "$(quiet vm list-skus -l "$LOCATION" --resource-type virtualMachines --size "$MACHINE" --query "[?length(restrictions)==\`0\`].name" -o tsv)" ]; then
    echo "ok    machine $MACHINE in $LOCATION"; else echo "NO    machine $MACHINE in $LOCATION"; bad=1; fi
  if database_region=$(find_database_region); then echo "ok    database in $database_region"; else echo "NO    no allowed region accepts a new database"; bad=1; fi
  return $bad
}

secret() { # name, then the value on the standard input: never in the list of running programs
  local f; f=$(mktemp); chmod 600 "$f"
  jq -Rs '{properties: {value: rtrimstr("\n")}}' >"$f"
  quiet rest --method put --url "https://management.azure.com$(out vault_id)/secrets/$1?api-version=2023-07-01" --body "@$f" >/dev/null \
    || { rm -f "$f"; stop "The vault refused $1"; }
  rm -f "$f"
}

answers() { # e-mail, region of the database. Written again each time: a Cloud Shell forgets its files
  cat >terraform.tfvars <<T
subscription_id   = "$sub"
tenant_id         = "$tenant"
administrator_id  = "$(quiet ad signed-in-user show --query id -o tsv)"
owner_email       = "$1"
location          = "$LOCATION"
database_location = "$2"
budget_start      = "$(date -u +%Y-%m-01)T00:00:00Z"
T
}

up() {
  local start=$SECONDS email key code box
  check || stop "Send this output."
  state
  email=$(out owner_email 2>/dev/null) || email=""
  if [[ $email != *@*.* ]]; then
    read -rp "Your e-mail, for the budget alerts and the first account: " email
    [[ $email == *@*.* ]] || stop "This is not an e-mail address."
  fi
  [[ $email =~ ^[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+$ ]] || stop "This address has characters that are not accepted here."
  # Azure has no way to move a database: a second run keeps the region of the first
  database_region=$(terraform output -raw database_location 2>/dev/null | grep -E '^[a-z0-9]+$' || echo "$database_region")
  answers "$email" "$database_region"
  echo "Paste your Groq key. Nothing shows while you paste. Press Enter alone for a site without written answers."
  read -rsp "Key: " key; echo
  key=${key//[[:space:]]/}
  if [ -n "$key" ]; then
    code=$(curl -s -o /dev/null -w '%{http_code}' -H @- https://api.groq.com/openai/v1/models <<<"Authorization: Bearer $key") || code=000
    [ "$code" = 200 ] || stop "Groq refuses this key (code $code)."
    echo "Groq accepts the key."
  fi

  say "1/3  Network, cluster, database and vault (10 to 20 minutes). Type yes to accept"
  echo "While it exists it uses your credit: about 6 dollars a day, an estimate. platform.sh down stops that."
  echo "Cloud Shell closes after 20 minutes without a key press: press Enter from time to time."
  terraform apply -input=true
  echo "Azure is ready after $(((SECONDS - start) / 60)) minutes."

  say "2/3  Keys into the vault"
  local first=1 password=""
  if quiet rest --method get --url "https://management.azure.com$(out vault_id)/secrets/secret-key?api-version=2023-07-01" >/dev/null 2>&1; then first=0; fi
  if [ $first = 1 ]; then # a new secret key would close every two-factor login
    password="$(openssl rand -hex 4)-$(openssl rand -hex 4)-$(openssl rand -hex 4)"
    secret owner-password <<<"$password"
    # Shown now, because a stop later must not lose it
    printf '\nFirst account of the website: %s\nIts password (keep it, it is shown once): %s\n' "$email" "$password"
    [ -n "$key" ] && secret llm-key <<<"$key"
    secret secret-key < <(openssl rand -hex 32)
  elif [ -n "$key" ]; then secret llm-key <<<"$key"; fi
  if quiet rest --method get --url "https://management.azure.com$(out vault_id)/secrets/llm-key?api-version=2023-07-01" >/dev/null 2>&1; then key=yes; else key=""; fi

  say "3/3  The website (5 to 10 minutes)"
  box=$(mktemp -d)
  cp -R ../../k8s/aerotrace "$box/chart"
  terraform output -json chart_values | jq --arg image "$IMAGE" --argjson model "$([ -n "$key" ] && echo true || echo false)" '
    . + {lab: ({image: $image, replicas: 2} + (if $model then {llmUrl: "https://api.groq.com/openai/v1", llmModel: "qwen/qwen3.8-27b", llmEffort: "none"} else {} end)), imagePullPolicy: "Always"}
    | .azure.modelKey = $model' >"$box/values.json"
  cat >"$box/namespace.yaml" <<'N'
apiVersion: v1
kind: Namespace
metadata: { name: aerotrace, labels: { pod-security.kubernetes.io/enforce: restricted } }
N
  local try
  for try in 1 2 3; do # the right to give orders takes some minutes to be known everywhere
    if (cd "$box" && order "kubectl apply -f namespace.yaml && (helm status aerotrace -n aerotrace 2>/dev/null | grep -q pending && helm uninstall aerotrace -n aerotrace --no-hooks; true) && helm upgrade --install aerotrace ./chart -n aerotrace -f values.json --wait --timeout 12m" --file .); then break; fi
    [ $try = 3 ] && { order "kubectl get pods,events -n aerotrace; for a in lab-migrate lab-setup lab proxy; do echo == \$a; kubectl logs -n aerotrace -l app=\$a --tail=15 --all-containers; done" || true; rm -rf "$box"; stop "The website did not start. Send this output. Running the same command again continues from here."; }
    echo "Not yet. New attempt in one minute."; sleep 60
  done
  rm -rf "$box"
  say "Waiting for $(out url)"
  for _ in $(seq 45); do curl -fsS --max-time 10 "$(out url)/api/health" >/dev/null 2>&1 && { code=online; break; }; sleep 8; done
  [ "${code:-}" = online ] || stop "The site does not answer yet. Send this whole output."
  echo "Online, $(((SECONDS - start) / 60)) minutes after the start."
  echo "Next: bash ops/azure/platform/platform.sh prove"
}

prove() {
  local host vault bad=0 url answer
  signed_in_for_the_cluster; state
  url=$(out url) host=$(out database_host) vault=$(out vault)
  line() { if [ "$1" = ok ]; then printf 'refused   %s\n' "$2"; else printf 'POSSIBLE  %s\n' "$2"; bad=1; fi; }
  say "The website"
  curl -fsS "$url/api/health" >/dev/null && echo "works     HTTPS, with a certificate that browsers accept" || bad=1
  [ "$(curl -s -o /dev/null -w '%{http_code}' "http://${url#https://}/")" = 308 ] && echo "works     HTTP is sent to HTTPS" || bad=1
  say "From the internet"
  timeout 8 bash -c "exec 3<>/dev/tcp/$host/5432" 2>/dev/null && line no "open a connection to the database" || line ok "open a connection to the database"
  answer=$(curl -s --max-time 10 "https://$vault.vault.azure.net/secrets?api-version=7.4" -H @- <<<"Authorization: Bearer $(az account get-access-token --resource https://vault.azure.net --query accessToken -o tsv 2>/dev/null)") || answer=""
  if grep -q '"value":' <<<"$answer"; then line no "read the vault, as the owner of the account"
  else line ok "read the vault, as the owner of the account ($(jq -r '.error.innererror.code // .error.code // empty' <<<"$answer" 2>/dev/null || true))"; fi
  timeout 8 bash -c "exec 3<>/dev/tcp/$(out cluster_address)/443" 2>/dev/null && line no "find the control of the cluster" || line ok "find the control of the cluster"
  say "Shared passwords"
  [ "$(quiet postgres flexible-server show -g "$GROUP" -n "$(out database)" --query authConfig.passwordAuth -o tsv)" = Disabled ] && line ok "sign in to the database with a password" || line no "sign in to the database with a password"
  quiet aks get-credentials -g "$GROUP" -n "$(out cluster)" --admin -f - >/dev/null 2>&1 && line no "download an administrator file of the cluster" || line ok "download an administrator file of the cluster"
  say "From inside the website, as an intruder"
  order "kubectl exec -n aerotrace deploy/aerotrace-lab -c lab -- aerotrace-lab check-access" || bad=1
  say "Secrets kept in the cluster (only Helm's own notes are expected)"
  order "kubectl get secrets -n aerotrace -o custom-columns=NAME:.metadata.name,TYPE:.type"
  say "Where it runs"
  order "kubectl get pods -n aerotrace -o wide"
  [ $bad = 0 ] && say "Every attack was refused." || stop "Something is open. Send this output."
}

down() {
  local start=$SECONDS
  state
  answers "$(out owner_email 2>/dev/null || echo nobody@example.org)" "$(out database_location 2>/dev/null || echo austriaeast)"
  say "This deletes the platform and its data. The public demo stays. Type yes to accept"
  terraform destroy -input=true
  [ "$(quiet group exists -n "$GROUP")" = true ] && stop "Something is left in $GROUP. Send this output."
  echo "Everything is deleted, in $(((SECONDS - start) / 60)) minutes. The cost has stopped."
}

case "${1:-}" in check | up | prove | down) "$1" ;; *) sed -n 2,6p "$0"; exit 1 ;; esac
