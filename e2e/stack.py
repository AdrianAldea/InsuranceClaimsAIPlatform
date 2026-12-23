"""Starts the whole platform in Docker and talks to it from the outside.

``Stack`` is the only place that knows about Docker and SQL (platform_client.py knows the API);
the tests read like the steps a person takes. In .NET terms: Testcontainers.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx2 as httpx
from platform_client import Platform, wait_until

REPO = Path(__file__).resolve().parents[1]
WEB = "http://localhost:3100"
MODEL = "http://localhost:11500"
GRAFANA = "http://localhost:3101"
PROJECT = "claims-e2e"  # never the normal app's project name (claims-ai)


class Stack(Platform):
    def __init__(self) -> None:
        super().__init__(WEB)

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
