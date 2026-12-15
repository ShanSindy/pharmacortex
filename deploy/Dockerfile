# syntax=docker/dockerfile:1
# PharmaCortex application image: built SPA + FastAPI (combined server). Built and verified on macOS/arm64 2026-12-14
# (docs/deployment.md). Base images are pinned to the multi-arch index digests that were tested; update tag and digest together.

FROM node:26-bookworm-slim@sha256:4a5807762790d6e489c993634938788d597859e636be4c5219f4f3690119ba2f AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json frontend/.npmrc ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/public ./public
COPY frontend/src ./src
RUN npm run build

FROM python:3.14-slim-bookworm@sha256:b295aff0442bf828c71e01c8e6f4eab2076635fd84acc31099132efda6baffb7 AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY deploy/requirements-runtime.txt ./
RUN pip install --require-hashes --no-deps -r requirements-runtime.txt
COPY alembic.ini ./
COPY migrations ./migrations
COPY src ./src
COPY docs/results/forecast_benchmark.json docs/results/stockout_benchmark.json docs/results/ai_eval_summary.json docs/results/interval_confirmation.json ./docs/results/
COPY --from=web /web/dist ./frontend/dist
COPY deploy/entrypoint.sh /usr/local/bin/pharmacortex-entrypoint
RUN chmod 0555 /usr/local/bin/pharmacortex-entrypoint
ENV PYTHONPATH=/app/src PHARMACORTEX_SECRETS_DIR=/run/secrets
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"
ENTRYPOINT ["pharmacortex-entrypoint"]
CMD ["python", "-m", "uvicorn", "pharmacortex.server:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1"]
