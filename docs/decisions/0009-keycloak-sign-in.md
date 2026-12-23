# 9. Keycloak for sign-in, for people and services

Date: 2026-12-23. Status: accepted.

## Context

Until now a request carried a fixed text such as `dev-ana`, which anybody could send. Phase 5
needs real accounts for staff and customers, and the policy service must stop answering
anyone who can reach its port. The project runs without Azure, so not Microsoft Entra ID.

## Decision

* **Keycloak**, free and in one container, speaks OpenID Connect like Entra ID. Moving to
  another provider changes settings, the realm file and one file of the screen (`auth.ts`).
* **The browser signs in with the authorization code flow and PKCE.** The password is typed
  on Keycloak's page only. The access token lives 5 minutes and stays in memory.
* **Keycloak sits behind the same address as the app** (`/auth`), so the browser needs no
  cross-site cookies, and Keycloak's admin pages stay on another port.
* **Each service checks tokens itself**, with Keycloak's public keys: signature, issuer,
  audience, time. There is no gateway that everything has to trust.
* **The worker has its own account.** Its token works for the policy service only, and each
  call names the claim's customer. The service answers about that customer's policies only.
* **The realm is a file in Git**, so a new environment has its accounts, roles and clients
  from the start. `compose.yaml` and the Helm chart read the same file.

## What else was possible

| Option | Why not |
| --- | --- |
| Our own user table with password hashes | Reset, lockout, sessions and two-factor sign-in are easy to get wrong |
| Session cookies set by the API (backend for frontend) | Safer against scripts in the page, but the API would keep sessions. Possible later in the YARP gateway of Phase 7 |
| Forwarding the customer's token to the policy service | A claim is worked on for days; the token lives 5 minutes, and no person is there |
| `ClientCredentialsAuth` of the MCP SDK | It finds Keycloak through the public address, which does not exist inside a container |

## Consequences

* A customer's policies are written on their account and in the policy service. Later the
  API should ask the policy service, or both should get them from one customer system.
* `EventSource` in the browser cannot send a header, so the live updates use a small package
  with the same behaviour that can. Before, the token was part of the address.
* PowerShell and the tests sign in with the password grant, on the client `claims-dev`. It is
  old and not for real users: remove that client in a real environment.
* The names on the claim's history now come from the table `person`, filled when somebody
  uses the app, because the API has no list of users any more.
