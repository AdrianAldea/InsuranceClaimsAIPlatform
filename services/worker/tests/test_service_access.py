"""The worker proves who it is and for whom it asks: its token, and the claim's customer."""

from __future__ import annotations

import json
import threading
from base64 import b64encode
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import httpx2
import psycopg
import pytest
from fastapi.testclient import TestClient
from workflow_helpers import COVERED, STAFF, intake_answer, new_claim, status, worker_process

from claims_worker.policy_service import InMemoryPolicyService, PolicyRefusedError
from claims_worker.service_token import ServiceToken, SignInError


class FakeKeycloak(HTTPServer):
    """Gives out token-1, token-2, ... The "policy service" on the same address accepts only
    ``accepted``, and remembers what it was sent."""

    issued = 0
    accepted = "token-1"
    seen: list[str]


class Handler(BaseHTTPRequestHandler):
    server: FakeKeycloak

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        given = self.headers.get("Authorization", "")
        if self.path == "/token":
            if given != "Basic " + b64encode(b"claims-worker:right").decode():
                return self._send(401, {"error": "unauthorized_client"})
            self.server.issued += 1
            answer = {"access_token": f"token-{self.server.issued}", "expires_in": 300}
            return self._send(200, answer)
        self.server.seen.append(given)
        return self._send(200 if given == f"Bearer {self.server.accepted}" else 401, {})

    def _send(self, code: int, body: dict[str, Any]) -> None:
        self.send_response(code)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def keycloak() -> Iterator[FakeKeycloak]:
    server = FakeKeycloak(("127.0.0.1", 0), Handler)
    server.seen = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def address(server: FakeKeycloak, path: str) -> str:
    return f"http://127.0.0.1:{server.server_port}{path}"


def test_one_token_serves_many_calls_until_it_is_about_to_end(
    keycloak: FakeKeycloak, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = [1000.0]
    monkeypatch.setattr("claims_worker.service_token.time.monotonic", lambda: clock[0])
    token = ServiceToken(address(keycloak, "/token"), "claims-worker", "right")
    assert [token.token(), token.token()] == ["token-1", "token-1"]
    clock[0] += 269  # 31 s left
    assert token.token() == "token-1"
    clock[0] += 1  # 30 s left: a call that starts now could arrive too late
    assert token.token() == "token-2"


def test_a_refused_token_is_replaced_once(keycloak: FakeKeycloak) -> None:
    """Keycloak was started again with new keys, so the token it gave before is no good."""
    token = ServiceToken(address(keycloak, "/token"), "claims-worker", "right")
    token.token()
    keycloak.accepted = "token-2"
    response = httpx2.post(address(keycloak, "/mcp"), auth=token, trust_env=False)
    assert response.status_code == 200
    keycloak.accepted = "nothing"
    response = httpx2.post(address(keycloak, "/mcp"), auth=token, trust_env=False)
    assert response.status_code == 401
    assert keycloak.seen == [f"Bearer token-{n}" for n in (1, 2, 2, 3)]  # no endless loop


def test_a_wrong_secret_says_where_to_look(keycloak: FakeKeycloak) -> None:
    token = ServiceToken(address(keycloak, "/token"), "claims-worker", "wrong")
    with pytest.raises(SignInError, match="Keycloak gave the worker no token.*401"):
        token.token()


def test_a_policy_is_only_read_for_its_own_customer() -> None:
    policies = InMemoryPolicyService()
    assert policies.for_customer("CUS-003").get_claim_history("POL-2026-0203")["claims"]
    for customer in ("CUS-001", ""):
        with pytest.raises(PolicyRefusedError):
            policies.for_customer(customer).get_claim_history("POL-2026-0203")


def test_the_worker_asks_for_the_customer_who_submitted_the_claim(
    api: TestClient, wordings_loaded: str
) -> None:
    """If a claim ever names someone else's policy, its data is not read: the claim stops and
    a person looks at it."""
    claim_id = new_claim(api)
    with psycopg.connect(wordings_loaded) as conn:
        row = conn.execute("SELECT customer_id FROM claim WHERE id = %s", (claim_id,)).fetchone()
        assert row == ("CUS-001",)
        conn.execute("UPDATE claim SET customer_id = 'CUS-002' WHERE id = %s", (claim_id,))
    with worker_process(wordings_loaded, [intake_answer(), COVERED]) as work:
        for _ in range(3):
            work()
    assert status(api, claim_id) == "needs_attention"
    claim = api.get(f"/claims/{claim_id}", headers=STAFF).json()
    assert "does not belong to the claim's customer" in claim["last_error"]
