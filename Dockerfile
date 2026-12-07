# syntax=docker/dockerfile:1

FROM node:22-bookworm-slim AS web
WORKDIR /src/client
RUN corepack enable && corepack prepare pnpm@10.15.1 --activate
COPY --link client/package.json client/pnpm-lock.yaml ./
RUN --mount=type=cache,id=pnpm,target=/pnpm/store \
    pnpm install --frozen-lockfile --store-dir /pnpm/store
COPY --link client/ ./
RUN pnpm build

FROM python:3.11-slim-bookworm AS runtime
RUN groupadd --gid 10001 lkgs \
    && useradd --uid 10001 --gid 10001 --create-home --no-log-init lkgs
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    rm -f /etc/apt/apt.conf.d/docker-clean \
    && echo 'Binary::apt::APT::Keep-Downloaded-Packages "true";' > /etc/apt/apt.conf.d/keep-cache \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        fontconfig \
        fonts-dejavu-core \
        libglib2.0-0 \
        libgomp1 \
    && fc-cache -f
WORKDIR /app
COPY --link server /app/server
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install "torch>=2.15.0" --index-url https://download.pytorch.org/whl/cpu \
    && /opt/venv/bin/pip install "/app/server[depth]" \
    && /opt/venv/bin/python -c "import torch; assert torch.version.cuda is None, torch.__version__"
COPY --from=web --link /src/client/dist /app/client/dist
COPY --link docker/entrypoint.sh /entrypoint.sh
RUN sed -i 's/\r$//' /entrypoint.sh && chmod 755 /entrypoint.sh \
    && mkdir -p /data/library /data/publish /data/models \
    && chown -R lkgs:lkgs /data
ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    LKGS_DATA_DIR=/data \
    LKGS_STATIC_DIR=/app/client/dist \
    HF_HOME=/data/models \
    LKGS_PORT=8000
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('LKGS_PORT', '8000'))"]
USER lkgs
ENTRYPOINT ["/entrypoint.sh"]

FROM runtime AS ffmpeg
USER root
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg
USER lkgs

FROM runtime
