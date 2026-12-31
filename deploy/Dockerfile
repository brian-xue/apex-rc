# The game with everything in it: client, all 22 maps, the pinned research code, the default backends (fast, NumPy). No PyTorch, no secrets, no laps.
# RACING_VERSION: the commit of vendor/racing, part of the key of every ghost. git -C vendor/racing rev-parse HEAD
FROM node:24.24.0-trixie-slim AS client
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

FROM python:3.11-slim-trixie
# What OpenCV asks for. Gym-Khana loads it, the game never draws with it
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0t64 && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_PREFERENCE=only-system UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml uv.lock README.md .python-version ./
RUN uv sync --locked --no-dev --no-install-project --no-cache
COPY vendor/racing vendor/racing
COPY backend backend
COPY tracks tracks
RUN uv sync --locked --no-dev --no-cache

# The maps lie in the home directory, where Gym-Khana looks for them. A map that is missing ends the build
ENV CAR_GAME_HOME=/data NUMBA_CACHE_DIR=/cache MPLCONFIGDIR=/cache/matplotlib
RUN useradd --uid 10001 --create-home game && mkdir /data /cache && chown game:game /data /cache
USER game
RUN car-game setup --no-client && test "$(ls ~/.gymkhana/maps/*/*_centerline.csv | wc -l)" -eq 22
COPY --from=client /app/backend/service/static backend/service/static

ARG RACING_VERSION
RUN echo "$RACING_VERSION" | grep -Eqx '[0-9a-f]{40}'
ENV CAR_GAME_RACING_VERSION=$RACING_VERSION
EXPOSE 8017
# Without Python: to start one took almost half a second of a processor on the server, every 15 s, in the middle of a race. A service that hangs is still found after a minute
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --start-interval=2s --retries=2 \
  CMD ["bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/8017 && printf 'GET /v1/ready HTTP/1.0\\r\\nHost: 127.0.0.1\\r\\n\\r\\n' >&3 && read -r -t 4 -u 3 _ code _ && [ \"$code\" = 200 ]"]
CMD ["car-game", "serve", "--host", "0.0.0.0"]
