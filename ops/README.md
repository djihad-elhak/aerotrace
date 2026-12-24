# Operations

| Folder | What it does | Tested |
| --- | --- | --- |
| [`azure/`](azure) | Public demo on Azure Container Apps, with Terraform | Online since 24 December 2026 |
| [`azure/platform/`](azure/platform) | Private cluster, database and vault, without passwords. One command to build, prove, delete | Plan, script and chart tested without Azure. **Not applied to a real account yet** |
| [`.github/workflows/deploy.yml`](../.github/workflows/deploy.yml) | Tests, image, update of Azure, check of the live site, return to the old image if it fails | Run many times. The return to the old image was never needed, so it is untested |
| [`monitoring/`](monitoring) | Prometheus, 5 alerts, Grafana dashboard | Prometheus on live metrics: all 8 panels return data, 2 alerts have unit tests. **Grafana itself not started** |
| [`eval/track.py`](../eval/track.py) | MLflow: records each evaluation, refuses a worse version | Run on the three real result files |
| [`airflow/`](airflow) | Weekly update of the regulations | Run twice with Airflow 3.0.2 on the real source |
| [`k8s/aerotrace/`](k8s/aerotrace) | Helm chart: website, question service, automatic scaling | Installed on k3s 1.32 with PostgreSQL 16, using hand-made images. **The images of the Dockerfile were not built there** |
| Offline mode, in [`k8s/aerotrace`](k8s/aerotrace) | Local model, no way out | On k3s, before and after: 5 ways out closed |
| [`spark/`](spark) | Near-identical rules across all of Title 14 | Run on one machine with 1 and 2 cores, not on a cluster |

## 1. Azure: the public demo

Visitors ask questions and give tasks to the agent, live. They change nothing: one button signs them in as a shared guest, and the database is thrown away with the container. Questions are not stored. To apply the daily limit, the site keeps a keyed fingerprint of the visitor's address, for at most two days.

**The language model.** The site sends each question and the passages it found to a model on the internet. Without a key, the search, the refusals and the regulations still work, but no sentence is written and the agent is off.

1. Create a free account and an API key at a provider with an OpenAI-compatible service, for example [Groq](https://console.groq.com/keys). Keep the key out of files, chats and GitHub.
2. Test it on your computer:

```bash
export AEROTRACE_LLM_URL=https://api.groq.com/openai/v1 AEROTRACE_LLM_MODEL=qwen/qwen3.8-27b AEROTRACE_LLM_EFFORT=none
read -rs AEROTRACE_LLM_KEY && export AEROTRACE_LLM_KEY     # paste the key: it is not shown and not kept in the history
aerotrace check-model                    # expected: "works"
python eval/run_agent.py                 # 24 agent tasks, about 100 calls: most of a free day
```

On 23 December 2026, Groq's page showed 10 requests a minute and 100 a day for each model. That is why the default setup has two models, a daily limit of 180 calls and 30 per visitor. **Check the current limits in your account.**

**The published results belong to Qwen3-8B** (see [`eval/FINAL_TEST.md`](../eval/FINAL_TEST.md)). A different model gives different results. Do not present those numbers as the accuracy of the live site.

**What your account allows.** Student accounts have limits on regions and processors. This reads them and changes nothing:

```bash
bash ops/azure/check.sh
```

**First time**

1. Put the project in a GitHub repository, branch `main`. The `ci` and `deploy` workflows run. `deploy` publishes the image and skips Azure for now.
2. On GitHub, open the package `aerotrace` and make it public, so that Azure can download it.
3. In [Azure Cloud Shell](https://shell.azure.com) (Bash), where nothing has to be installed:

```bash
git clone https://github.com/djihad-elhak/aerotrace && bash aerotrace/ops/azure/site.sh
```

It turns on the services, finds a region that your account allows, keeps the Terraform state in a private storage account, asks for the key of the language model without showing it, lists what it will create, and waits for your `yes`. Run it again to update: give the key again, or the site loses its model.

4. Copy the four lines at the end to GitHub: Settings > Secrets and variables > Actions > **Variables**.
5. Run the `deploy` workflow once by hand. From now on, each change on `main` that passes the tests goes online.

**Cost.** The site sleeps when nobody visits, and there is no database to pay for. Logs stop at 0.1 GB a day. You get an e-mail at 50% and 90% of the monthly budget. An e-mail does not stop spending: check the Cost page now and then. To remove the site: `bash ops/azure/site.sh destroy`. The state stays in the group `rg-aerotrace-state`.

**First visit after a pause is slow**, because the site has to wake up. Open the link yourself a minute before an interview.

The Terraform state holds the secret key and the key of the language model. It is in a storage account with no public access. Do not share it.

### The secure platform

The demo above is one public container. This is the same website as a company would run it on private documents: a private cluster, a private database, a private vault, and no password between them. It costs money while it exists, so one command builds it and one deletes it.

```
internet ──HTTPS──> Caddy ──> website (2 copies, 2 machines) ──private link──> PostgreSQL
                                    │                         ──private link──> Key Vault
                                    └──HTTPS──> Microsoft sign-in, language model
you ──> Azure (checks and records who asks) ──> control of the cluster (no public address)
```

```bash
bash ops/azure/platform/platform.sh check   # is the account ready? Creates nothing
bash ops/azure/platform/platform.sh up      # builds it, or continues after a stop
bash ops/azure/platform/platform.sh prove   # attacks it and prints what was refused
bash ops/azure/platform/platform.sh down    # deletes everything
```

| Question | Answer |
| --- | --- |
| What is on the internet? | Ports 80 and 443 of Caddy. Not the database, the vault or the control of the cluster |
| Where is the database password? | There is none. Kubernetes signs who the pod is, Microsoft gives it a token for about an hour, PostgreSQL accepts the token |
| What if someone takes over the website? | They have its rights: read and write rows. They cannot change a table, rewrite the activity log, reach the cluster's control or the machine's keys (`aerotrace-lab check-access` tries) |
| Who can change the tables? | Another identity, used for some seconds during an update |
| Where are the keys? | In the vault, read as files. They are not in Kubernetes secrets, nor in Terraform's state |
| Who can give orders to the cluster? | A Microsoft account that Azure allows. The shared administrator file is switched off |

**Choices for a student account:** at most 6 processors, so 2 machines and room for a third during an update. Azure refuses new databases to some accounts in some regions, so the database can be in another region: the private link crosses regions.

**Tested so far:** the plan against a simulated Azure, and the whole chart on k3s 1.32 with a real PostgreSQL. There, a program played Microsoft's sign-in service, a Kubernetes secret played the vault, and a small forwarder played Caddy (Caddy itself is tested on GitHub). Without the network rules, `check-access` finds two ways out, so it does see a hole. **Azure itself has not run this yet.**

**Limits**

- What a pod may reach on the internet is limited to port 443, not to names. That needs a paid firewall. For documents that must not leave, use the offline mode below: then nothing goes out.
- The website can read every key of the vault, the first password of the owner included. Change that password after the first sign-in.
- The free control plane has no promise of availability, and the proxy has one copy.
- There is no company sign-in: this account cannot register an application with Microsoft.

## 2. MLflow: which version may be used

```bash
pip install -e ".[mlops]"
python eval/track.py log eval/results/answers_test_Qwen3-4B-Q4-K-M.json && python eval/track.py promote
python eval/track.py log eval/results/answers_test_Qwen-Qwen3-8B.json && python eval/track.py promote
mlflow ui --backend-store-uri sqlite:///mlflow.db    # http://127.0.0.1:5000
```

The candidate must be tested on the same questions, give no more false answers than the champion and at least as many correct ones, and be better on one of the two. With the real results, 8B replaces 4B, and 0.6B is refused.

`eval/gate.py` is the quick gate: search only, no language model. It runs in CI and before each update of the regulations.

## 3. Monitoring

```bash
docker compose --env-file lab/deploy/.env -f lab/deploy/docker-compose.yml -f ops/monitoring/docker-compose.yml up -d --build
```

The unusual part is drift. Nobody tells you that an answer was wrong, but the relevance scores move when people start asking about something else. The index is PSI = sum((p - r) ln(p / r)) over four score bins, where r is the share of a bin among the 84 reference questions and p its share among the last 200. Above 0.25, read the last questions and extend the test set.

## 4. Airflow: weekly update

`fetch` > `something new?` > `compare` > `index` > `quality gate` > `publish`. If nothing changed, it stops early. If a part is missing or the search gets worse, the version in use stays. Publishing replaces one link, so a reader sees the old text or the new one, never a mixture.

```bash
export AEROTRACE_HOME=$PWD AEROTRACE_STORE=$HOME/aerotrace-store
export AIRFLOW__CORE__DAGS_FOLDER=$PWD/ops/airflow/dags
airflow standalone
```

To use the published text, start the service with `AEROTRACE_CORPUS=$AEROTRACE_STORE/current` and restart it after an update.

## 5. Kubernetes

```bash
kind create cluster --name aerotrace
docker build -f lab/deploy/Dockerfile -t aerotrace:dev . && docker build -f lab/deploy/Dockerfile --target answers -t aerotrace-answers:dev .
kind load docker-image aerotrace:dev aerotrace-answers:dev --name aerotrace
kubectl create namespace aerotrace
kubectl -n aerotrace create secret generic aerotrace --from-literal=database-url="postgresql+psycopg://USER:PASSWORD@HOST/DB" --from-literal=secret-key="$(openssl rand -hex 32)"    # and llm-key, if you use a hosted model
helm install aerotrace ops/k8s/aerotrace -n aerotrace --set host=lab.example.org --set lab.image=aerotrace:dev --set answers.image=aerotrace-answers:dev
```

### Offline mode: nothing leaves

For documents that must not leave the network. The language model runs inside the cluster, and every connection to the outside is refused, name servers included.

```bash
docker build -f lab/deploy/Dockerfile --target llm -t aerotrace-llm:dev .     # holds the model file
helm install aerotrace ops/k8s/aerotrace -n aerotrace --set host=lab.example.org --set lab.image=aerotrace:dev \
  --set answers.enabled=false --set llm.enabled=true --set llm.image=aerotrace-llm:dev \
  --set offline.enabled=true --set offline.database=10.0.0.5/32      # the address in database-url too, not a name
helm test aerotrace -n aerotrace --logs                              # tries to get out: it must fail
```

On one machine with Docker: `docker compose -f docker-compose.yml -f offline.yml up -d --build`, then `exec app aerotrace-lab check-offline`.

**Four layers**

1. The application does not start if any of its models is outside (`LAB_OFFLINE`), the reserve model included.
2. The network rules allow the website to reach its database and its model. The model can reach nothing.
3. A guard container holds each program back until every way out is closed.
4. `check-offline` tries five ways out and fails if one works.

**Tested on k3s 1.32**, with addresses that play the internet and really answer:

| Way out | Without the rules | With the rules |
| --- | --- | --- |
| Web server by address, ports 443 and 80 | Open | Blocked |
| Public name server | Open | Blocked |
| Names on the internet | Open | Blocked |
| Key service of the cloud machine | Open | Blocked |
| The model, from the website | Works | Works |
| The model, from another namespace | Not tried | Blocked |

No packet arrived outside while questions on a private document were answered with its page.

**A hole that the rules leave.** They apply shortly after a pod starts. In three tries a new pod got out for 0.1, 0.9 and 0.6 seconds (6, 43 and 28 connections). This is why the guard exists.

**Limits**

- **Some clusters ignore network rules without saying so.** On Azure (AKS), choose a network policy engine when you create the cluster. `helm test` tells you.
- The images were made by hand, with llama.cpp built from its source. The `llm` target of the Dockerfile was not built here. In Docker, the closed network was tested with the website and the model, not with the whole compose file, and name lookups failed there even without the rules, so that line proves nothing for Docker.
- Rules stop connections, not people: someone with access to the cluster can change them.
- **The small model shows that the chain works. It is not a good model**: see the table in [`eval/OFFLINE.md`](../eval/OFFLINE.md). With a GPU, run a larger one in vLLM and set `lab.llmUrl` to its address.

### Database and scaling

You need a PostgreSQL that the cluster can reach. Automatic scaling needs [metrics-server](https://github.com/kubernetes-sigs/metrics-server), and the address needs an ingress controller: kind has neither by default.

**Measured on one machine with 2 cores (k3s)**

| Test | Result |
| --- | --- |
| Update under load, first version | 87 of 6,452 requests failed |
| Update under load, after adding a 10-second wait before stopping | 0 of 11,947 failed |
| One website copy deleted under load | 0 of 5,968 failed |
| Question service under load (search only, no LLM) | From 1 to 3 copies automatically |
| Speed with 3 copies | **No gain** (0.55 and 0.53 answers per second): they share the same 2 cores. More copies help only with more machines |

## 6. Spark

```bash
pip install pyspark
python ops/spark/similar_sections.py PATH/parts similar.csv            # Spark
python ops/spark/similar_sections.py PATH/parts similar.csv --exact    # one process
```

| 5,855 sections of Title 14 | Time | Similar pairs |
| --- | --- | --- |
| One Python process, every pair | **3 s** | 319 |
| Spark, 1 core | 66 s | 314 |
| Spark, 2 cores | 57 s | 314 |

**Spark is the wrong tool at this size.** Starting it and moving data costs more than the work, and MinHash misses 5 pairs. It becomes useful when the data no longer fits on one machine. The job is here to show the method and that measurement.

271 of the pairs are in two different parts, for example 115 between small and large helicopters (27 and 29): when one is amended, the other should be read.
