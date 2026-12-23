# Phase 5 walkthrough: sign-in, dashboards and Kubernetes

> **This page describes phase 5 as it was built.** Later phases may change some of it; "Since
> then" at the end lists what. For the platform as it runs today, read
> [architecture.md](../architecture.md).

Phase 5 goal from the plan: *a new environment can be created from the repository alone.* The
weeks before had test users that anybody could pick, a policy service that answered any
caller, and no view of how the platform is doing.

| Part | Where | Proved by |
| --- | --- | --- |
| Sign-in for people | `infra/helm/claims/files/keycloak`, `claims_api/auth.py`, `web/src/auth.ts` | `test_sign_in.py` (API and e2e), `App.test.tsx` |
| Sign-in for the worker, and the customer check | `service_token.py`, `policy_client.py`, `PolicyService/Access` | `AccessTests.cs`, `test_policy_client_integration.py` |
| Whose claim is it? Names behind the ids | migration `0011`, `claim_service.py` | `test_people.py` |
| Dashboard and alerts | `infra/helm/claims/files/grafana`, `grafana_user.py` | `test_grafana_user.py`, `test_dashboards.py` |
| Helm chart, on a kind cluster | `infra/helm/claims`, `infra/kind` | `test_smoke.py`, on a new cluster for every pull request |

---

## Step 1. Accounts in a file: the Keycloak realm

Keycloak is a ready-made sign-in server: accounts, passwords, sessions, roles. Everything in it
is grouped in a *realm*. Ours is one JSON file, `claims-realm.json`, that Keycloak reads when
it starts. The file has three kinds of things:

| In the file | Ours | In Entra ID words |
| --- | --- | --- |
| Roles | `customer`, `handler`, `team_lead`, `specialist`, `policy_reader` | App roles |
| Clients: programs that ask for tokens | `claims-web` (the screen), `claims-dev` (PowerShell and tests), `claims-worker` | App registrations |
| Users | Ana, Adrian and the others, with a `person_id` and, for customers, their `policies` | Users |

`${TEST_USER_PASSWORD}` and two more names in the file are filled in from the environment, so
the file in Git has no password.

**Review:** in the file, find the client `claims-web` and its `redirectUris`. Keycloak sends
people back to these addresses only. With `*` there, a fake site could collect sign-ins.

---

## Step 2. The screen: `web/src/auth.ts`

The library `keycloak-js` does what MSAL.js does for Entra ID. Three choices matter:

* **Tokens stay in memory.** A script that gets into the page can read `localStorage`, even
  days later. The price: after a reload the page has no token, so a hidden frame
  (`silent-check-sso.html`) asks Keycloak whether this browser is still signed in.
* **The page asks the API who is signed in** (`GET /me`) and does not read the token itself.
  So the screen and the API can never disagree about somebody's role.
* **Live updates send a header now.** The browser's own `EventSource` cannot, which is why the
  token used to be part of the address, where servers write it into their log files. The
  package `eventsource` works the same and can.

**Try it:** press F12, open *Network*, sign in, and open the request `me`. Copy the text after
`Bearer` into https://jwt.ms and look for `roles`, `person_id`, `aud` and `exp`.

---

## Step 3. The API checks the token: `claims_api/auth.py`

A token is JSON with a signature. Everybody can read it, nobody can change it. The class
`TokenVerifier` checks the signature with Keycloak's public keys, then who made it, for whom
and until when. Everything after that stayed as it was: `require("handler", "team_lead")`
guards the same endpoints.

Two mistakes that this code avoids on purpose:

* `algorithms=["RS256"]` is fixed. A library that believes the token's own `alg` field accepts
  a token that says "none", with no signature at all.
* The audience is checked. Without it, the worker's token for the policy service would also
  open the claims API.

**Review:** `test_sign_in.py` makes its own keys and sends a wrong token of every kind.

---

## Step 4. The worker signs in too

No person is there when the worker runs, so it signs in as itself with a secret (*client
credentials*). `service_token.py` keeps the token until shortly before it ends.

On the .NET side `Access/SignIn.cs` is plain `AddJwtBearer`. The more interesting part is
`Access/CustomerCheck.cs`: the token proves that the *worker* is calling, but a bug or a trick in
a claim's text could still make it ask for somebody else's policy. So every call names the
claim's customer, and the service answers about that customer only. The name travels in the
MCP field `_meta`, which the model never sees.

**Try it:** the third command of LAUNCH.md, *Ask the policy service a question over MCP*.

---

## Step 5. Who reported this claim? (migration `0011`)

The worker needs the claim's customer for step 4, so `claim.customer_id` is new. The migration
fills it for old claims from their permanent history. The table `person` holds the last known
name behind each id, because the API has no list of users any more.

---

## Step 6. Dashboards and alerts

Grafana reads the numbers from PostgreSQL; nothing new is measured. The rules are the plan's
table *What to watch*. Two choices:

* **Its database user sees columns, not tables.** `GRANT SELECT (id, status, ...)` leaves out
  every column with a text about a person. A test tries the forbidden ones.
* **Everything is a file.** The dashboard cannot be changed on the screen, so what you see is
  what is in Git. To change it: *Export > JSON* in Grafana, then put it in the file.

`recommendation.answer` is a small new column that PostgreSQL fills from the JSON next to it, so
that Grafana can count the answers without reading the explanations.

**Review:** `test_grafana_user.py` runs every query of the dashboard and the alerts, so a
renamed column breaks a test and not a chart that nobody looks at.

---

## Step 7. The Helm chart

[kubernetes.md](../kubernetes.md) explains the cluster, the files and the commands. Read its
sections 4 and 5 next to `templates/api.yaml`: that file has every idea once, the others repeat
them.

Things that went wrong while building it, and what they teach:

| What happened | Why | Now |
| --- | --- | --- |
| The API waited for minutes although the database was up | A connection that starts too early can hang and not fail | The waiting container gives up after 3 seconds and tries again |
| Every install restarted every service, without a change | Docker writes the build time into an image, so its content, and with it our tag, was always new | The install script switches that off |
| The first draft allowed two workers | A worker takes back all "running" jobs when it starts, also those of a colleague | Exactly one, and an update stops the old one first |

---

## Step 8. The pipeline

The job *Install on Kubernetes* makes a new cluster for every pull request, installs the chart,
runs the smoke test, installs again and tests again. It is part of the release gate.

## What phase 5 does not do yet

* No https, no Keycloak production mode, no network policies: the list is in
  [kubernetes.md, section 8](../kubernetes.md#8-what-a-real-environment-would-change).
* Alerts are shown in Grafana only; nobody gets a message.
* One worker, so one claim at a time.

## Your tasks

1. Sign in as Ana and, in a private window, as Adrian, and take one claim to its letter.
2. In Keycloak's admin pages, give Mihai a second policy, `POL-2026-0042` (Ana's), and report a
   claim on it as Mihai. After about 90 seconds it stops at *Needs attention*, and the last error
   says why. Which of the two checks stopped it, and why are two better than one?
3. Install the chart on kind, delete the `api` pod, and watch Kubernetes bring it back.
