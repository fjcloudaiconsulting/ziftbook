# syntax=mirror.gcr.io/docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
FROM mirror.gcr.io/library/python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d AS base
COPY --from=ghcr.io/astral-sh/uv:0.13.15@sha256:9e1afff0fa28872489c48436636abdb8b81f1a7cb4ad2052e73cb28b834f0027 /uv /uvx /bin/
ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=0 \
    PYTHONUNBUFFERED=1
WORKDIR /app

# Local development: dev dependencies, reload on source changes synced by `docker compose up --watch`.
FROM base AS dev
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-install-project
COPY . .
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload", "--reload-dir", "app", "--no-proxy-headers"]

# ZIF-230: the photo decoder's isolation tests (tests/test_photo_isolation.py) in this image's own
# interpreter and Pillow, on the architecture being built, as the pods' non-root uid: the child's
# limits, syscall filter (per-architecture tables) and memory headroom are proven where they ship.
# They need no database. The prod image mounts this stage's marker, so it never builds without it.
FROM dev AS photo-check
USER 10001:10001
RUN PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider tests/test_photo_isolation.py \
    && touch /tmp/photo-check.ok

FROM base AS build
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-install-project --no-dev

# Release images: runtime dependencies and app code only, non-root.
FROM mirror.gcr.io/library/python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d AS runtime
RUN useradd --system --uid 10001 --no-create-home app
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY app ./app
COPY licenses ./licenses
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1
USER app

# Migrations image: the init container (Kubernetes, Compose) that must succeed before the backend starts.
# `alembic upgrade head` is a no-op at head, and env.py's advisory lock makes concurrent runs wait their turn.
FROM runtime AS migrations
COPY pyproject.toml ./
COPY migrations ./migrations
# service.version on its telemetry, like the backend's (app/tracing.py).
ARG APP_VERSION=dev
ENV ZIF_APP_VERSION=$APP_VERSION
CMD ["alembic", "upgrade", "head"]

# Backend image. The worker reuses it with another command.
FROM runtime AS prod
RUN --mount=type=bind,from=photo-check,source=/tmp/photo-check.ok,target=/tmp/photo-check.ok true
ARG APP_VERSION=dev
ARG APP_REVISION=dev
ENV ZIF_APP_VERSION=$APP_VERSION \
    ZIF_APP_REVISION=$APP_REVISION
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers", "--no-server-header"]
