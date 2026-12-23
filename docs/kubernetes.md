# The platform on Kubernetes

The same platform, on a Kubernetes cluster on your own PC. It is not needed for using the app
([LAUNCH.md](../LAUNCH.md) and `docker compose` are simpler). It shows how the platform would
run on real servers, and that this repository alone is enough to create a new environment.

[kind](https://kind.sigs.k8s.io) ("Kubernetes in Docker") puts a whole cluster in one Docker
container. It is real Kubernetes: the files below would work on a cloud cluster too, except
for the addresses. Nothing here costs money.

| Section | |
| --- | --- |
| [1](#1-install-the-tools-once) to [3](#3-use-it) | Install it and use it |
| [4](#4-what-is-in-the-cluster) and [5](#5-from-compose-to-kubernetes) | How it works |
| [6](#6-everyday-commands) | Look inside, restart, go back |
| [7](#7-the-check-on-github) | The smoke test on every pull request |
| [8](#8-what-a-real-environment-would-change) | What is still different from production |

## 1. Install the tools once

In PowerShell, then open a new window:

```powershell
winget install Kubernetes.kind Kubernetes.kubectl Helm.Helm
```

| Tool | What it does | In .NET terms |
| --- | --- | --- |
| `kind` | Makes and removes the cluster | |
| `kubectl` | Talks to a cluster: shows what runs, reads logs | `docker` commands, for a cluster |
| `helm` | Fills in the files in `infra/helm/claims` and sends them to the cluster | NuGet for a running system: install, update, go back to a version |

## 2. Install the platform

Docker Desktop must be running. The app from `docker compose` can stay on: the cluster has its
own ports and its own database.

```powershell
uv run python infra/kind/deploy.py
```

The first time takes 5 to 10 minutes, mostly downloads. The script prints every command that
it runs, so you can also type them yourself:

| Step | Command | Why |
| --- | --- | --- |
| 1 | `kind create cluster --config infra/kind/cluster.yaml` | A cluster with three open ports on your PC |
| 2 | `docker compose build ...` | The four images, exactly as for `docker compose` |
| 3 | `docker tag ...` | A tag made from the image's content, so Kubernetes sees which image changed |
| 4 | `kind load docker-image ...` | The cluster has its own image store and cannot see your PC's |
| 5 | `helm upgrade --install claims infra/helm/claims ...` | Creates or updates everything, and waits until all of it is ready |

After a change in the code, run the same line again. It restarts only the services that
changed; without a change it restarts nothing.

Two options, one at a time:

| Add | What it does |
| --- | --- |
| `--scans` | Also starts Docling, which reads scanned documents. Its image needs about 5 GB of disk |
| `--scripted-model` | For tests, without Ollama: the fixed answers of the browser tests stand in for the models and for Docling |

Use the same option each time: without `--scans`, the next run removes Docling again.

## 3. Use it

| What | Where | Sign in as |
| --- | --- | --- |
| The claims screen | http://localhost:3200 | `ana`, `adrian`, ... with password `claims`, as in LAUNCH.md |
| Dashboards and alerts | http://localhost:3201 | nobody, to look |
| Keycloak admin pages | http://localhost:3202/auth/admin | `admin`, with a generated password (below) |

The other passwords are made at the first install and exist only in the cluster. To read one:

```powershell
kubectl get secret claims-secrets -n claims -o go-template='{{index .data `keycloak-admin-password` | base64decode}}'
```

To remove the cluster with all its data: `uv run python infra/kind/deploy.py --delete`.

## 4. What is in the cluster

```mermaid
flowchart TD
    browser([Your browser])

    subgraph kind["kind: one Docker container, namespace claims"]
        web["web<br/>nginx + React"]
        keycloak["keycloak<br/>sign-in"]
        grafana["grafana<br/>dashboards, alerts"]
        api["api<br/>FastAPI"]
        worker["worker<br/>agents, always one"]
        policy["policy-service<br/>.NET, MCP"]
        db[("db<br/>PostgreSQL + its disk")]
        files[("claim-files<br/>a disk: PDFs, photos")]
        docling["docling<br/>reads scans, only with --scans<br/>may call nobody"]
        migrate["migrate<br/>a Job: runs once per release"]
        secret[/"claims-secrets<br/>all passwords"/]
    end
    ollama["Ollama on your PC"]

    browser -- ":3200" --> web
    browser -- ":3201" --> grafana
    browser -. ":3202, admin pages only" .-> keycloak
    web -- "/api" --> api
    web -- "/auth" --> keycloak
    api --> db
    worker --> db
    worker -- "MCP with a token" --> policy
    api -- "saves uploads" --> files
    worker -- "reads them" --> files
    worker -- "scans" --> docling
    worker --> ollama
    grafana -- "reads numbers only" --> db
    migrate --> db
```

| Kubernetes word | What it is | Here |
| --- | --- | --- |
| Pod | One running copy of a program | `api-7c9...`, `worker-5d8...` |
| Deployment | "Keep this many pods running, and replace them safely" | `api`, `worker`, `policy-service`, `web`, `keycloak`, `grafana`, `docling` |
| StatefulSet | The same, for a program with its own disk | `db` |
| Job | Runs once, until it succeeds | `migrate-1`, `migrate-2`, one per release |
| Service | A fixed name for pods that come and go | `http://api:8000` works in the whole cluster |
| PersistentVolumeClaim | "Give me a disk of this size". It stays when a pod is replaced | `claim-files`, shared by `api` and `worker`; `models`, for the classifier that looks for hidden instructions |
| NetworkPolicy | Who may call whom | `docling`: only the worker may call it, and it may call nobody, because a scan is a file from a stranger |
| ConfigMap, Secret | Files and passwords, given to a pod | The Keycloak realm, the dashboards, `claims-secrets` |
| Probe | A question Kubernetes asks each pod: ready for work? still alive? | `/health/ready`, `/health/live` |

### The files

| File in `infra/` | What it holds |
| --- | --- |
| `helm/claims/values.yaml` | Everything that may differ between environments: addresses, images, passwords, model settings, memory |
| `kind/values.yaml` | What is different on your PC: only the test users' password |
| `helm/claims/templates/` | One file per service. `{{ .Values... }}` is replaced from the values |
| `helm/claims/files/` | The Keycloak realm, the dashboard and the alert rules. `compose.yaml` uses the same files |
| `kind/deploy.py`, `kind/cluster.yaml` | The steps of section 2 |
| `kind/test_smoke.py` | The check of section 7 |

To see the finished files without a cluster: `helm template claims infra/helm/claims`.

## 5. From Compose to Kubernetes

| Question | `compose.yaml` | The chart |
| --- | --- | --- |
| How does one service find another? | By its name, `http://api:8000` | The same names, as Services. So nginx and the settings did not change |
| In which order do they start? | `depends_on` | All at once. The API and the worker have a small first container that waits until the migrations of this release are done |
| Where are passwords? | In the file, for your PC only | Generated at the first install and kept in one Secret. Nothing secret is in Git |
| What if a program stops? | `restart: unless-stopped` starts it again | Kubernetes always starts it again |
| How does an update work? | Stop, then start | The new pod must be ready before the old one goes. The worker is the exception: old one first, because there must never be two |
| Where are uploaded files? | In the volume `claim-files` | On a disk with the same name. One machine at a time can use it, which is enough here |
| How is the scan reader kept apart? | An `internal` network | A NetworkPolicy |
| Who runs the programs? | A normal user in our images | A normal user in **every** pod: no root, no extra rights, no key to the cluster |

## 6. Everyday commands

```powershell
kubectl config use-context kind-claims                       # talk to this cluster
kubectl config set-context --current --namespace claims      # so that "-n claims" is not needed

kubectl get pods                          # what runs
kubectl logs deploy/worker --follow       # like "docker compose logs -f worker"
kubectl describe pod -l app.kubernetes.io/name=api           # why does it not start? (see Events)
kubectl exec -it db-0 -- psql -U claims -d claims            # look inside the database

kubectl delete pod -l app.kubernetes.io/name=api             # try it: a new one appears at once
helm history claims                       # every install and update
helm rollback claims                      # back to the one before (the database stays as it is)
```

| Problem | Fix |
| --- | --- |
| `ImagePullBackOff` | The cluster cannot download an image. Check your internet connection; Kubernetes tries again by itself |
| `Pending` for minutes | Not enough memory. Give Docker Desktop at least 6 GB: *Settings > Resources* |
| `CrashLoopBackOff` | The program stops right after its start. `kubectl logs <pod> --previous` says why |
| Claims stop at *Needs attention* | The cluster cannot reach Ollama on your PC. Start Ollama, or install with `--scripted-model` |
| The smoke test says it waited for "the API to be kept out" | Your cluster's network ignores NetworkPolicies, so the scan reader is not kept apart. The rest works. kind needs a Linux kernel with `CONFIG_NFT_QUEUE` for them |
| A claim says that the scan reader is not running | Install again with `--scans` |
| *Invalid redirect uri* or 401 after the sign-in | `urls.web` in the values is not the address in your browser. They must be the same text |

## 7. The check on GitHub

Every pull request installs the chart on a new, empty cluster (job *Install on Kubernetes* in
`ci.yml`) and runs `infra/kind/test_smoke.py`:

1. a browser gets the screen, and Keycloak's sign-in page for this address;
2. one claim goes from the report to the letter, through all services;
3. the worker reads the lines of a scanned estimate that the API saved;
4. the API and the policy service refuse a call without a token;
5. the scan reader is kept apart: only the worker reaches it, and it reaches nobody;
6. Grafana reaches the database.

Then it installs a second time and checks again. The smoke test does not repeat the rules
from the other tests. It finds what only an install can break: a wrong address, a missing
setting, or a password that two services do not share. To run it on your PC:

```powershell
uv run python infra/kind/deploy.py --scripted-model
uv run pytest infra/kind
```

## 8. What a real environment would change

This cluster is a copy of production for learning and testing. Before real people use it:

* **Sign-in:** Keycloak in production mode with its own database. Here it runs in development
  mode and keeps everything in memory, so a restart signs everyone out. Remove the test users
  and the client `claims-dev` from the realm file.
* **https:** an Ingress or Gateway with a certificate, in place of ports on your PC.
* **Database:** a managed PostgreSQL, or an operator, with backups that are tested.
* **Images:** a registry with signed images, in place of `kind load`.
* **Uploaded files:** a file share that several machines can use, or object storage, with
  backups.
* **Walls inside the cluster:** network policies for every service, so that only the ones that
  need the database can reach it (Phase 7 of the plan). Today only Docling has one.
* **More than one worker** (Phase 8): the worker first has to stop taking back the jobs of
  another one at its start.
