"""Starts the whole platform in Docker and talks to it from the outside.

``Stack`` is the only place that knows about Docker, SQL and HTTP; the tests read like the
steps a person takes. In .NET terms: Testcontainers plus a typed HttpClient.
"""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx2 as httpx

REPO = Path(__file__).resolve().parents[1]
WEB = "http://localhost:3100"
MODEL = "http://localhost:11500"
PROJECT = "claims-e2e"  # never the normal app's project name (claims-ai)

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


class Stack:
    def __init__(self) -> None:
        self.http = httpx.Client(base_url=f"{WEB}/api", timeout=30, trust_env=False)

    # --- Docker ---------------------------------------------------------------------

    def compose(self, *args: str) -> str:
        files = ["-f", "compose.yaml", "-f", "e2e/compose.e2e.yaml"]
        if extra := os.environ.get("E2E_COMPOSE_EXTRA"):
            files += ["-f", extra]  # for example a build proxy on your network
        result = subprocess.run(  # noqa: S603  fixed command, no user input
            ["docker", "compose", "-p", PROJECT, *files, *args],  # noqa: S607
            cwd=REPO,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode != 0:
            raise RuntimeError(f"docker compose {' '.join(args)} failed:\n{result.stderr[-4000:]}")
        return result.stdout

    def start(self) -> None:
        self.down()  # an earlier run that was stopped half-way must not leave old claims
        self.compose("up", "-d", "--build")
        wait_until(self.ready, "the API and the model to answer", timeout=120)

    def down(self) -> None:
        # 1 s to stop: nothing here is worth a clean shutdown.
        self.compose("down", "--volumes", "--remove-orphans", "--timeout", "1")

    def ready(self) -> bool:
        try:
            # Through nginx, as the browser does.
            return self.http.get("/health/ready").is_success and self._model_answers()
        except httpx.HTTPError:
            return False

    def _model_answers(self) -> bool:
        return httpx.get(MODEL, trust_env=False).is_success

    def kill(self, service: str) -> None:
        """Like a power cut. For a moment after it, Docker still lists the container as running,
        and ``compose start`` would then skip it without a word."""
        self.compose("kill", service)
        wait_until(
            lambda: service not in self.compose("ps", "--services", "--status", "running").split(),
            f"{service} to stop",
        )

    @contextmanager
    def model_mode(self, mode: str) -> Iterator[None]:
        """Break the model inside the ``with`` block (see model_server.py)."""
        self._set_mode(mode)
        try:
            yield
        finally:
            self._set_mode("ok")

    def _set_mode(self, mode: str) -> None:
        httpx.put(f"{MODEL}/mode", content=mode, trust_env=False).raise_for_status()

    def skip_retry_waits(self, claim_id: str) -> None:
        """The worker waits 30 s and 60 s between attempts. Tests move the clock instead."""
        self.sql(
            "UPDATE claim_job SET run_after = now()"  # noqa: S608  the id comes from the API
            f" WHERE claim_id = '{claim_id}' AND status = 'queued'"
        )

    def sql(self, statement: str) -> str:
        return self.compose(
            "exec", "-T", "db", "psql", "-U", "claims", "-d", "claims", "-tAc", statement
        ).strip()

    # --- the API, as one of the test users --------------------------------------------

    def call(
        self, method: str, path: str, user: str, json: Json | None = None, expect: int | None = None
    ) -> Any:
        headers = {"Authorization": f"Bearer dev-{user}"}
        response = self.http.request(method, path, headers=headers, json=json)
        if expect is not None:
            assert response.status_code == expect, f"{response.status_code}: {response.text}"
        else:
            assert response.is_success, f"{response.status_code}: {response.text}"
        return response.json() if response.content else None

    def report_claim(self, user: str, **claim: Any) -> str:
        """A submitted claim, made through the API: for tests about what happens later."""
        body = {"documents": ["repair_estimate", "police_report"], **claim}
        claim_id: str = self.call("POST", "/claims", user, body)["id"]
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
