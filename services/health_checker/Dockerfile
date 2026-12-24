# Build from the repository root: docker build -f services/health_checker/Dockerfile .
FROM ghcr.io/astral-sh/uv:0.11.33@sha256:77280f2f771df71f90786c314fe1bbc1e023feac652969bbf139c280babf2eb7 AS uv

FROM python:3.14.11-slim@sha256:38252129834048ebaf378a26f982717f92dc6328708291e8638eb3d9c5940e58 AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY packages/bms_common/pyproject.toml packages/bms_common/
COPY services/health_checker/pyproject.toml services/health_checker/
RUN uv sync --frozen --no-dev --package bms-health-checker --no-install-workspace
COPY packages/bms_common/src packages/bms_common/src
COPY services/health_checker/src services/health_checker/src
RUN uv sync --frozen --no-dev --package bms-health-checker --no-editable

FROM python:3.14.11-slim@sha256:38252129834048ebaf378a26f982717f92dc6328708291e8638eb3d9c5940e58
COPY --from=build /app/.venv /app/.venv
USER 10001
ENTRYPOINT ["/app/.venv/bin/python", "-m", "bms_health_checker"]
