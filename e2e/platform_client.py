"""The platform from the outside, over HTTP, as one of the test users.

Used by the end-to-end tests (on Docker Compose) and by the smoke test (on Kubernetes,
infra/kind). In .NET terms: a typed HttpClient.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import httpx2 as httpx

PASSWORD = "claims"  # noqa: S105  of every test user, see compose.yaml

Json = dict[str, Any]


def wait_until(check: Any, what: str, timeout: float = 60, every: float = 0.5) -> Any:
    """Call ``check`` until it returns something true. Never a fixed sleep: the test goes on
    as soon as the app is ready, and says what it waited for when it is not."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if result := check():
            return result
        time.sleep(every)
    raise AssertionError(f"waited {timeout:.0f} s for: {what}")


class Platform:
    def __init__(self, web: str) -> None:
        self.web = web
        self.http = httpx.Client(base_url=f"{web}/api", timeout=30, trust_env=False)
        self.tokens: dict[str, str] = {}

    def token(self, user: str) -> str:
        """A real token from Keycloak, without a browser. Only the client "claims-dev"
        allows this, and its tokens live for an hour, longer than a test run."""
        if user not in self.tokens:
            response = httpx.post(
                f"{self.web}/auth/realms/claims/protocol/openid-connect/token",
                data={
                    "grant_type": "password",
                    "client_id": "claims-dev",
                    "username": user,
                    "password": PASSWORD,
                },
                trust_env=False,
            )
            assert response.is_success, response.text
            self.tokens[user] = response.json()["access_token"]
        return self.tokens[user]

    def call(
        self, method: str, path: str, user: str, json: Json | None = None, expect: int | None = None
    ) -> Any:
        headers = {"Authorization": f"Bearer {self.token(user)}"}
        response = self.http.request(method, path, headers=headers, json=json)
        if expect is not None:
            assert response.status_code == expect, f"{response.status_code}: {response.text}"
        else:
            assert response.is_success, f"{response.status_code}: {response.text}"
        return response.json() if response.content else None

    def report_claim(self, user: str, files: dict[str, Path] | None = None, **claim: Any) -> str:
        """A submitted claim, made through the API: for tests about what happens later.
        ``files`` are uploads by their kind: {"repair_estimate": Path("estimate.pdf")}."""
        body = {"documents": ["repair_estimate", "police_report"], **claim}
        claim_id: str = self.call("POST", "/claims", user, body)["id"]
        for kind, path in (files or {}).items():
            response = self.http.post(
                f"/claims/{claim_id}/files",
                headers={"Authorization": f"Bearer {self.token(user)}"},
                data={"kind": kind},
                files={"file": (path.name, path.read_bytes())},
            )
            assert response.is_success, f"{response.status_code}: {response.text}"
        self.call("POST", f"/claims/{claim_id}/submit", user)
        return claim_id

    def status(self, claim_id: str) -> str:
        status: str = self.call("GET", f"/claims/{claim_id}", "adrian")["status"]
        return status

    def wait_for_status(self, claim_id: str, status: str) -> None:
        wait_until(lambda: self.status(claim_id) == status, f"{claim_id} to be {status}")

    def actions(self, claim_id: str) -> list[str]:
        """The claim's history (audit log), oldest first."""
        events = self.call("GET", f"/claims/{claim_id}/audit", "adrian")
        return [event["action"] for event in events]
