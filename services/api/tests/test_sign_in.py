"""The token check itself, with real signed tokens and the public keys read over HTTP.

Every other API test replaces this check (fake_sign_in.py), so each rule in ``TokenVerifier``
is broken here once: a token that breaks it must be refused.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fake_sign_in import use_fake_sign_in
from fastapi.testclient import TestClient

from claims_api.auth import TokenVerifier, get_verifier
from claims_api.main import app

ISSUER = "http://localhost:3000/auth/realms/claims"
Json = dict[str, Any]
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC_PEM = KEY.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)


def public_jwk(key: rsa.RSAPrivateKey, kid: str) -> Json:
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    return {**jwk, "kid": kid, "use": "sig", "alg": "RS256"}


class KeyServer(HTTPServer):
    """Stands in for Keycloak's public-key address."""

    keys: list[Json]


class KeyHandler(BaseHTTPRequestHandler):
    server: KeyServer

    def do_GET(self) -> None:
        body = json.dumps({"keys": self.server.keys}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def key_server() -> Iterator[KeyServer]:
    server = KeyServer(("127.0.0.1", 0), KeyHandler)
    server.keys = [public_jwk(KEY, "k1")]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def ask(key_server: KeyServer) -> Iterator[Callable[[str], Any]]:
    """Calls GET /me with a token, checked by the real verifier."""
    url = f"http://127.0.0.1:{key_server.server_port}/certs"
    verifier = TokenVerifier(ISSUER, "claims-api", url)
    app.dependency_overrides[get_verifier] = lambda: verifier
    with TestClient(app) as client:
        yield lambda token: client.get("/me", headers={"Authorization": f"Bearer {token}"})
    use_fake_sign_in()


def claims(**changes: Any) -> Json:
    now = int(time.time())
    everything = {
        "iss": ISSUER,
        "aud": "claims-api",
        "sub": "3f0c",
        "iat": now,
        "exp": now + 300,
        "person_id": "CUS-001",
        "preferred_username": "ana",
        "name": "Ana Marin",
        "roles": ["customer", "offline_access"],
        "policies": ["POL-2026-0042"],
        **changes,
    }
    return {key: value for key, value in everything.items() if value is not None}


def token(key: rsa.RSAPrivateKey = KEY, kid: str = "k1", **changes: Any) -> str:
    return jwt.encode(claims(**changes), key, algorithm="RS256", headers={"kid": kid})


def test_a_good_token_says_who_is_calling(ask: Callable[[str], Any]) -> None:
    response = ask(token())
    assert response.status_code == 200
    assert response.json() == {
        "name": "ana",
        "full_name": "Ana Marin",
        "role": "customer",
        "policies": ["POL-2026-0042"],
    }


def hs256_with_the_public_key() -> str:
    """An old attack: sign with the public key, which everyone can read, and call it HS256."""
    header = {"alg": "HS256", "typ": "JWT", "kid": "k1"}
    parts = [jwt.utils.base64url_encode(json.dumps(p).encode()) for p in (header, claims())]
    signing_input = b".".join(parts)
    algorithm = jwt.algorithms.HMACAlgorithm(jwt.algorithms.HMACAlgorithm.SHA256)
    signature = jwt.utils.base64url_encode(algorithm.sign(signing_input, PUBLIC_PEM))
    return b".".join([signing_input, signature]).decode()


@pytest.mark.parametrize(
    "bad",
    [
        lambda: token(exp=int(time.time()) - 60),
        lambda: token(exp=None),
        lambda: token(iss="http://evil.example/auth/realms/claims"),
        lambda: token(aud="policy-service"),
        lambda: token(aud=None),
        lambda: token(key=OTHER_KEY),
        lambda: token(key=OTHER_KEY, kid="k2"),
        lambda: jwt.encode(claims(), None, algorithm="none", headers={"kid": "k1"}),  # type: ignore[arg-type]
        hs256_with_the_public_key,
        lambda: "dev-ana",
        lambda: "",
    ],
    ids=[
        "expired",
        "never expires",
        "another issuer",
        "made for the policy service",
        "made for nobody",
        "signed by someone else",
        "unknown key",
        "not signed",
        "signed with the public key",
        "a test user of the first release",
        "empty",
    ],
)
def test_a_bad_token_is_refused(ask: Callable[[str], Any], bad: Callable[[], str]) -> None:
    response = ask(bad())
    assert response.status_code == 401
    assert response.json() == {"detail": "sign in first"}


@pytest.mark.parametrize(
    "changes",
    [{"roles": []}, {"roles": ["customer", "handler"]}, {"person_id": None}],
    ids=["no role", "two roles", "no person id"],
)
def test_an_account_that_is_not_set_up_gets_403(
    ask: Callable[[str], Any], changes: dict[str, Any]
) -> None:
    assert ask(token(**changes)).status_code == 403


def test_new_keys_in_keycloak_need_no_restart(
    ask: Callable[[str], Any], key_server: KeyServer
) -> None:
    assert ask(token()).status_code == 200
    key_server.keys = [public_jwk(OTHER_KEY, "k2")]
    app.dependency_overrides[get_verifier]().keys.cooldown_duration = 0  # as if 5 s later
    assert ask(token(key=OTHER_KEY, kid="k2")).status_code == 200


def test_keycloak_away_is_not_the_callers_fault() -> None:
    verifier = TokenVerifier(ISSUER, "claims-api", "http://127.0.0.1:9/certs")  # nothing there
    app.dependency_overrides[get_verifier] = lambda: verifier
    try:
        with TestClient(app) as client:
            response = client.get("/me", headers={"Authorization": f"Bearer {token()}"})
    finally:
        use_fake_sign_in()
    assert response.status_code == 503


def test_a_token_in_the_address_is_not_accepted(client: TestClient) -> None:
    """Addresses end up in the logs of proxies, so a token does not belong there."""
    del client.headers["Authorization"]
    assert client.get("/claims?token=dev-ana").status_code == 401
