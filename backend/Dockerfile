FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

# Copy project files and sources
COPY backend/pyproject.toml backend/README.md ./
COPY backend/app/ ./app/
COPY backend/alembic/ ./alembic/
COPY backend/alembic.ini ./
COPY fixtures/ ./fixtures/

# Install dependencies and package into venv
RUN uv venv /opt/venv && uv pip install --python /opt/venv .

ENV PATH="/opt/venv/bin:$PATH"
ENV PORT=8080
ENV FIXTURES_DIR="/app/fixtures/carriers"

EXPOSE 8080

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
