# syntax=docker/dockerfile:1.7
# SprintFlow backend — community self-host image.
# Build from the repo root:  docker build -f Dockerfile.app -t sprintflow-app ./backend
#
# Deps come from uv.lock; the app itself runs FROM SOURCE via PYTHONPATH
# (not a wheel install — the sdist→wheel path flattens src/py/app and
# produces an empty package with this layout). `python -m app` is the
# entry point (app/__main__.py self-configures sys.path).
#
# The SPA is served by the `web` tier (frontend/Dockerfile → caddy),
# mirroring the native production topology (caddy → granian). Migrations
# run via the one-shot `migrator` service (app database upgrade).

ARG PYTHON_VERSION=3.13
FROM python:${PYTHON_VERSION}-slim-bookworm AS runtime

# tini for signal handling; curl for healthchecks; git (Sprinty/xberg doc deps)
RUN apt-get update \
    && apt-get install -y --no-install-recommends tini ca-certificates curl git \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /workspace/app

# dependency layer first (cache-friendly)
COPY pyproject.toml uv.lock README.md ./

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_SYSTEM_PYTHON=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1 \
    PYTHONPATH=/workspace/app/src/py \
    PATH="/workspace/app/.venv/bin:/usr/local/bin:$PATH"

RUN --mount=type=cache,id=uv-cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project --no-editable

# application source (run from source — see header)
COPY src ./src

# runtime directories (attachment storage mounts here in compose)
RUN mkdir -p /workspace/app/storage \
    && groupadd --system --gid 65532 nonroot \
    && useradd --no-create-home --system --uid 65532 --gid 65532 nonroot \
    && chown -R nonroot:nonroot /workspace

USER nonroot
WORKDIR /workspace/app/src/py

STOPSIGNAL SIGTERM
EXPOSE 8000
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["python", "-m", "app", "run", "--host", "0.0.0.0", "--port", "8000"]

LABEL org.opencontainers.image.title="SprintFlow Backend" \
      org.opencontainers.image.description="SprintFlow Community Edition backend (AGPL-3.0)" \
      org.opencontainers.image.licenses="AGPL-3.0"
