"""The Keycloak realm file against the rest of the repository. The same facts are in two
places (who holds which policy; which roles exist), so this keeps them equal."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fake_sign_in import TEST_USERS

from claims_api.auth import ROLES

REPO = Path(__file__).resolve().parents[3]
REALM = json.loads((REPO / "infra/helm/claims/files/keycloak/claims-realm.json").read_text("utf-8"))
SEED = json.loads(
    (REPO / "services/policy-service/src/PolicyService/Data/seed.json").read_text("utf-8")
)
PEOPLE = {u["username"]: u for u in REALM["users"] if "serviceAccountClientId" not in u}
CLIENTS = {client["clientId"]: client for client in REALM["clients"]}


def attribute(user: dict[str, Any], name: str) -> list[str]:
    values: list[str] = user["attributes"].get(name, [])
    return values


def test_every_role_of_the_api_exists_in_keycloak() -> None:
    assert {role["name"] for role in REALM["roles"]["realm"]} >= ROLES


def test_customers_hold_the_policies_that_the_policy_service_says() -> None:
    held: dict[str, list[str]] = {customer["id"]: [] for customer in SEED["customers"]}
    for policy in SEED["policies"]:
        held[policy["customer_id"]].append(policy["number"])
    customers = [user for user in PEOPLE.values() if user["realmRoles"] == ["customer"]]
    assert {attribute(u, "person_id")[0]: attribute(u, "policies") for u in customers} == held


def test_the_test_users_are_the_people_in_keycloak() -> None:
    fake = {u.name: (u.id, u.role, u.policies) for u in TEST_USERS.values()}
    real = {
        name: (attribute(u, "person_id")[0], u["realmRoles"][0], tuple(attribute(u, "policies")))
        for name, u in PEOPLE.items()
    }
    assert fake == real


def test_no_password_or_secret_is_in_the_file() -> None:
    """They come from the environment: compose.yaml, or a Kubernetes secret."""
    assert CLIENTS["claims-worker"]["secret"] == "${WORKER_CLIENT_SECRET}"  # noqa: S105
    for user in PEOPLE.values():
        assert [c["value"] for c in user["credentials"]] == ["${TEST_USER_PASSWORD}"]


def test_people_cannot_change_their_own_id_or_policies() -> None:
    """Keycloak has an account page where people edit their profile."""
    component = REALM["components"]["org.keycloak.userprofile.UserProfileProvider"][0]
    profile = json.loads(component["config"]["kc.user.profile.config"][0])
    edit = {a["name"]: a["permissions"]["edit"] for a in profile["attributes"]}
    assert edit["person_id"] == edit["policies"] == ["admin"]


def test_the_browser_client_has_no_password_login() -> None:
    web = CLIENTS["claims-web"]
    assert not web["directAccessGrantsEnabled"]
    assert web["attributes"]["pkce.code.challenge.method"] == "S256"
