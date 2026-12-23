"""Does the platform work after an install on Kubernetes? A few checks across all services.

    uv run python infra/kind/deploy.py --scripted-model
    uv run pytest infra/kind

The rules of the platform are tested elsewhere (docs/testing.md). This looks for what only an
install can break: a wrong address, a missing setting, a password that two services do not
share. GitHub Actions runs it on a new, empty cluster for every pull request.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import httpx2 as httpx
import pytest
from platform_client import Platform, wait_until

WEB = "http://localhost:3200"
GRAFANA = "http://localhost:3201"
KEYCLOAK_ADMIN = "http://localhost:3202"
SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples"


@pytest.fixture(scope="module")
def platform() -> Platform:
    return Platform(WEB)


def in_cluster(python: str, service: str = "worker") -> str:
    """Run a line of Python in a service's container, as if that service did it."""
    command = ["kubectl", "--context", "kind-claims", "--namespace", "claims"]
    command += ["exec", f"deploy/{service}", "--container", service, "--", "python", "-c", python]
    result = subprocess.run(command, capture_output=True, text=True, check=True)  # noqa: S603
    return result.stdout.strip()


def test_a_browser_gets_the_screen_and_the_sign_in_page() -> None:
    assert "<title>Insurance claims</title>" in httpx.get(WEB, trust_env=False).text
    sign_in = httpx.get(
        f"{WEB}/auth/realms/claims/protocol/openid-connect/auth",
        params={
            "client_id": "claims-web",
            "redirect_uri": f"{WEB}/",  # Keycloak refuses an address that it does not know
            "response_type": "code",
            "scope": "openid",
            "code_challenge": "x" * 43,
            "code_challenge_method": "S256",
        },
        trust_env=False,
    )
    assert sign_in.status_code == 200, sign_in.text
    assert 'name="password"' in sign_in.text


def test_administrators_sign_in_on_their_own_address() -> None:
    """The realm "master" is the administrators' own. It is not reachable through the web app,
    so its sign-in page must be on the address of the admin pages."""
    known = f"{KEYCLOAK_ADMIN}/auth/realms/master/.well-known/openid-configuration"
    sign_in = httpx.get(known, trust_env=False).json()["authorization_endpoint"]
    assert sign_in.startswith(f"{KEYCLOAK_ADMIN}/auth/")


def test_a_claim_goes_from_report_to_letter(platform: Platform) -> None:
    """Every service takes part: web, API, database, Keycloak, worker, policy service, model."""
    claim_id = platform.report_claim(
        "ana",
        policy_number="POL-2026-0042",
        incident_date="2026-11-14",
        description="I drove into a pole and broke the bumper.",
        amount_claimed="900.00",
        estimate=[{"line_id": "L1", "description": "Front bumper", "net": "900.00"}],
    )
    platform.wait_for_status(claim_id, "ready_for_decision")
    approve = {"recommendation_version": 1, "action": "approve"}
    platform.call("POST", f"/claims/{claim_id}/decision", "adrian", approve)
    platform.wait_for_status(claim_id, "approved")
    claim = platform.call("GET", f"/claims/{claim_id}", "ana")
    assert "We will pay 700.00 EUR." in claim["decision_letter"]


def test_the_worker_reads_a_scan_that_the_api_saved(platform: Platform) -> None:
    """The two share a disk, and the worker sends the scan on to the scan reader."""
    claim_id = platform.report_claim(
        "ana",
        files={"repair_estimate": SAMPLES / "ana-repair-estimate-scan.pdf"},
        policy_number="POL-2026-0042",
        incident_date="2026-11-14",
        description="I drove into a pole and broke the bumper.",
        amount_claimed="0.00",
        estimate=[],
    )
    platform.wait_for_status(claim_id, "ready_for_decision")
    lines = platform.call("GET", f"/claims/{claim_id}/estimate", "adrian")
    assert [line["line_id"] for line in lines] == ["L1", "L2", "L3", "L4"]


def test_nobody_gets_in_without_a_token(platform: Platform) -> None:
    assert platform.http.get("/claims").status_code == 401
    call = "httpx2.post('http://policy-service:8080/mcp', json={}).status_code"
    assert in_cluster(f"import httpx2; print({call})") == "401"


def reaches(service: str, target: str, port: int) -> bool:
    """Can one service open a connection to another?"""
    address = in_cluster(f"import socket; print(socket.gethostbyname('{target}'))")
    attempt = f"socket.socket().connect_ex(('{address}', {port}))"
    code = f"import socket; socket.setdefaulttimeout(3); print({attempt})"
    return in_cluster(code, service) == "0"


def test_the_scan_reader_is_kept_apart() -> None:
    """A scan is a file from a stranger. Only the worker may send one to the scan reader, and
    the scan reader may call nobody (templates/network.yaml)."""
    assert reaches("worker", "db", 5432)  # so a "no" below is the rule, not a broken network
    assert reaches("worker", "docling", 5001)
    wait_until(lambda: not reaches("api", "docling", 5001), "the API to be kept out", every=1)
    wait_until(lambda: not reaches("docling", "db", 5432), "the scan reader to be kept in", every=1)


def test_grafana_reads_the_claims_database() -> None:
    def answers() -> bool:
        health = httpx.get(f"{GRAFANA}/api/datasources/uid/claims-db/health", trust_env=False)
        return health.is_success and bool(health.json()["status"] == "OK")

    wait_until(answers, "Grafana to reach the database")
