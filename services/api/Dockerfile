# Image for the claims API. Build from the repository root:
#   docker build -f services/api/Dockerfile -t claims-api .
FROM python:3.13-slim AS base

# uv installs exactly the versions in uv.lock, like `dotnet restore` with a lock file.
RUN pip install --no-cache-dir uv==0.14.0
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /app

# Copy the project files first so the dependency layer is cached between code changes.
COPY pyproject.toml uv.lock ./
COPY services/api/pyproject.toml services/api/pyproject.toml
COPY services/documents/pyproject.toml services/documents/pyproject.toml
COPY services/worker/pyproject.toml services/worker/pyproject.toml
RUN for package in api/src/claims_api documents/src/claims_documents worker/src/claims_worker; do \
      mkdir -p services/$package && touch services/$package/__init__.py; done \
 && uv sync --frozen --no-dev --package claims-api --no-install-workspace

COPY services/documents services/documents
COPY services/api services/api
RUN uv sync --frozen --no-dev --package claims-api

# Run as a normal user, not root.
# A new volume takes over the owner of the folder it is mounted on.
RUN useradd --create-home app && mkdir -p /data/files && chown -R app:app /data
USER app
ENV PATH="/opt/venv/bin:$PATH"
EXPOSE 8000
CMD ["uvicorn", "claims_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
