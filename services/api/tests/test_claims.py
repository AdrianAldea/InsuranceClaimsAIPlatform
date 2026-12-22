"""API tests for creating and reading claims."""

from fastapi.testclient import TestClient

ANA = {
    "policy_number": "POL-2026-0042",
    "incident_date": "2026-11-14",
    "description": "My parked car was hit in the supermarket car park. Rear bumper damaged.",
    "amount_claimed": "1840.00",
}


def test_create_claim_returns_a_draft_with_a_reference(client: TestClient) -> None:
    response = client.post("/claims", json=ANA)

    assert response.status_code == 201
    body = response.json()
    assert body["customer_status"] == "Draft"  # a customer sees no internal status
    assert body["reference"].startswith("CLM-")
    assert body["amount_claimed"] == "1840.00"  # money travels as text, never a float


def test_claim_numbers_increase(client: TestClient) -> None:
    first = client.post("/claims", json=ANA).json()["reference"]
    second = client.post("/claims", json=ANA).json()["reference"]
    assert int(second.removeprefix("CLM-")) == int(first.removeprefix("CLM-")) + 1


def test_read_a_claim(client: TestClient) -> None:
    created = client.post("/claims", json=ANA).json()

    response = client.get(f"/claims/{created['id']}")

    assert response.status_code == 200
    assert response.json() == created


def test_unknown_claim_is_404(client: TestClient) -> None:
    response = client.get("/claims/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404


def test_list_returns_newest_first(client: TestClient) -> None:
    client.post("/claims", json=ANA)
    newest = client.post("/claims", json={**ANA, "description": "Hail damage on the roof."}).json()

    listed = client.get("/claims").json()

    assert listed[0]["id"] == newest["id"]
    assert len(listed) == 2


def test_invalid_claims_are_refused_with_reasons(client: TestClient) -> None:
    cases = [
        {**ANA, "amount_claimed": "-5"},
        {**ANA, "amount_claimed": "10.999"},
        {**ANA, "incident_date": "2999-01-01"},
        {**ANA, "description": "short"},
        {k: v for k, v in ANA.items() if k != "policy_number"},
    ]
    for case in cases:
        response = client.post("/claims", json=case)
        assert response.status_code == 422, case


def test_health(client: TestClient) -> None:
    assert client.get("/health/live").json() == {"status": "ok"}
    assert client.get("/health/ready").json() == {"status": "ok"}
