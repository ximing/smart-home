# syntax=docker/dockerfile:1

FROM node:22-bookworm-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --home-dir /opt/smart-home --create-home smart-home

WORKDIR /opt/smart-home

COPY pyproject.toml uv.lock .python-version ./
COPY src ./src
COPY --from=web /web/dist ./web-dist

RUN chown -R smart-home:smart-home /opt/smart-home

USER smart-home

ENV UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    PATH="/opt/smart-home/.venv/bin:${PATH}" \
    SMART_HOME_STATE_DIR=/var/lib/smart-home \
    SMART_HOME_WEB_DIST=/opt/smart-home/web-dist

# 基础镜像自带 CPython 3.11。uv 镜像里的解释器索引已经没有 3.11.16，
# 所以这里直接用镜像里的 python，不再下载。开发机的 .python-version 仍是 3.11.16。
RUN python3.11 --version \
    && uv sync --frozen --no-dev --no-cache --python /usr/local/bin/python3.11

EXPOSE 8300

CMD ["smart-home", "serve"]
