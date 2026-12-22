# Image for the agent worker. Build from the repository root:
#   docker build -f services/worker/Dockerfile -t claims-worker .
FROM python:3.13-slim

RUN pip install --no-cache-dir uv==0.14.0
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app

# Dependencies first, cached between code changes (same pattern as the API image).
COPY pyproject.toml uv.lock ./
COPY services/api/pyproject.toml services/api/pyproject.toml
COPY services/worker/pyproject.toml services/worker/pyproject.toml
RUN mkdir -p services/api/src/claims_api services/worker/src/claims_worker \
 && touch services/api/src/claims_api/__init__.py services/worker/src/claims_worker/__init__.py \
 && uv sync --frozen --no-dev --package claims-worker --no-install-workspace

COPY services/worker services/worker
COPY data/policies data/policies
RUN uv sync --frozen --no-dev --package claims-worker

RUN useradd --create-home app
USER app
ENV PATH="/opt/venv/bin:$PATH"
# Load (or refresh) the policy wordings, then take jobs until stopped. "exec" puts the worker
# in the place of the shell, so that it receives the stop signal itself.
CMD ["sh", "-c", "python -m claims_worker.retrieval.loader && exec python -m claims_worker.runner"]
