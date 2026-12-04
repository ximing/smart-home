# syntax=docker/dockerfile:1

FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --home-dir /opt/smart-home --create-home smart-home

WORKDIR /opt/smart-home

COPY pyproject.toml uv.lock .python-version ./
COPY src ./src

RUN chown -R smart-home:smart-home /opt/smart-home

USER smart-home

ENV UV_PYTHON=3.11.16 \
    UV_PYTHON_INSTALL_DIR=/opt/smart-home/.python \
    UV_LINK_MODE=copy \
    PATH="/opt/smart-home/.venv/bin:${PATH}" \
    SMART_HOME_STATE_DIR=/var/lib/smart-home

RUN uv python install 3.11.16 \
    && uv sync --frozen --no-dev --no-cache

EXPOSE 8300

CMD ["smart-home", "serve"]
