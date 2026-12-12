FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml uv.lock ./
# Prod build với UV_SYNC_ARGS=--no-dev (docker-compose.prod.yml) để bỏ pytest
ARG UV_SYNC_ARGS=""
RUN uv sync --frozen --no-install-project $UV_SYNC_ARGS
COPY . .
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000"]
