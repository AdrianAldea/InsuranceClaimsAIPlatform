"""The worker's own access token, for its calls to the policy service.

No person is present when the worker runs, so it signs in as itself: it sends its client id
and secret to Keycloak and gets a token that is good for five minutes (the OAuth 2.0 *client
credentials* grant). The policy service checks that token on every call.

``ServiceToken`` is an ``httpx2.Auth``: the HTTP client asks it to add the header to each
request. In .NET terms it is a ``DelegatingHandler`` that gets and caches a token.

The MCP SDK has ``ClientCredentialsAuth`` for this, but it finds Keycloak through the issuer
address in the token. Here that address is the one the browser uses (localhost:3000), which
does not exist inside the worker's container, so this asks Keycloak directly.
"""

from __future__ import annotations

import threading
import time
from collections.abc import AsyncGenerator, Generator
from functools import lru_cache

import httpx2

from claims_worker.settings import get_settings

RENEW_SECONDS_BEFORE_END = 30


class SignInError(RuntimeError):
    """Keycloak did not give the worker a token."""


class ServiceToken(httpx2.Auth):
    """Adds ``Authorization: Bearer ...``. Thread-safe: the coverage and fraud steps call the
    policy service at the same time, on two threads."""

    def __init__(self, token_url: str, client_id: str, client_secret: str) -> None:
        self._token_url = token_url
        self._client = (client_id, client_secret)
        self._lock = threading.Lock()
        self._token = ""
        self._renew_at = 0.0

    def token(self) -> str:
        with self._lock:
            if time.monotonic() >= self._renew_at:
                self._token, seconds = self._sign_in()
                self._renew_at = time.monotonic() + seconds - RENEW_SECONDS_BEFORE_END
            return self._token

    def _sign_in(self) -> tuple[str, int]:
        try:
            response = httpx2.post(
                self._token_url,
                data={"grant_type": "client_credentials"},
                auth=self._client,
                timeout=10,
            )
            response.raise_for_status()
        except httpx2.HTTPError as error:
            raise SignInError(f"Keycloak gave the worker no token: {error}") from error
        answer = response.json()
        return answer["access_token"], int(answer["expires_in"])

    def forget(self) -> None:
        """Get a new token at the next call."""
        with self._lock:
            self._renew_at = 0.0

    def auth_flow(self, request: httpx2.Request) -> Generator[httpx2.Request, httpx2.Response]:
        request.headers["Authorization"] = f"Bearer {self.token()}"
        response = yield request
        if response.status_code == httpx2.codes.UNAUTHORIZED:
            # Keycloak restarted with new keys, for example: one more try with a new token.
            self.forget()
            request.headers["Authorization"] = f"Bearer {self.token()}"
            yield request

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        """The MCP client is async. Asking Keycloak blocks this thread for a few
        milliseconds every five minutes; nothing else runs on its event loop."""
        flow = self.auth_flow(request)
        outgoing = next(flow)
        while True:
            response = yield outgoing
            try:
                outgoing = flow.send(response)
            except StopIteration:
                return


@lru_cache
def get_service_token() -> ServiceToken:
    settings = get_settings()
    return ServiceToken(
        settings.oidc_token_url, settings.worker_client_id, settings.worker_client_secret
    )
