# 1. One Python workspace managed by uv

Date: 2026-12-20. Status: accepted.

**Context.** The API and the worker are separate Python services that share some code and
must use the same package versions.

**Decision.** Use a uv workspace: one root `pyproject.toml`, one `pyproject.toml` per
service, one `uv.lock` for all of them.

**Consequences.** One command installs everything (`uv sync --all-packages`); CI, Docker and
every developer install identical versions. A service that needs a conflicting version of a
package would have to leave the workspace.
