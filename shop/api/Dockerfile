# Build from the repository root, as v1 (the good release) or v2 (the bad one):
# docker build -f shop/api/Dockerfile --build-arg SHOP_VERSION=v1 .
FROM ghcr.io/astral-sh/uv:0.11.33@sha256:77280f2f771df71f90786c314fe1bbc1e023feac652969bbf139c280babf2eb7 AS uv

FROM python:3.14.11-slim@sha256:38252129834048ebaf378a26f982717f92dc6328708291e8638eb3d9c5940e58 AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dependencies first, so changing the code does not install them again.
COPY pyproject.toml uv.lock ./
COPY shop/api/pyproject.toml shop/api/
RUN uv sync --frozen --no-dev --package bms-shop-api --no-install-workspace
COPY shop/api/src shop/api/src
RUN uv sync --frozen --no-dev --package bms-shop-api --no-editable

FROM python:3.14.11-slim@sha256:38252129834048ebaf378a26f982717f92dc6328708291e8638eb3d9c5940e58
COPY --from=build /app/.venv /app/.venv
USER 10001
ARG SHOP_VERSION=v1
ENV SHOP_VERSION=$SHOP_VERSION
EXPOSE 8000
# Often while starting, then seldom: every check starts a new program, which costs CPU.
HEALTHCHECK --interval=15s --timeout=2s --start-period=30s --start-interval=1s --retries=3 \
  CMD ["/app/.venv/bin/python", "-c", "import urllib.request as r; r.urlopen('http://127.0.0.1:8000/healthz', timeout=1)"]
CMD ["/app/.venv/bin/python", "-m", "shop_api"]
