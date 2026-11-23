FROM ghcr.io/astral-sh/uv:0.9.13-python3.14-bookworm

WORKDIR /app

# Install additional system dependencies for lxml and other packages
RUN apt-get update && apt-get install -y \
    build-essential \
    libavif-dev pkg-config \
    libjpeg-dev \
    gcc unzip zip \
    python3-dev \
    libxml2-dev \
    libxslt1-dev \
    libffi-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY src/requirements.txt .

# Give wheel downloads a generous timeout; the default 30s can fail on large
# packages (e.g. openai) over slower networks.
ENV UV_HTTP_TIMEOUT=120

RUN uv pip install -r requirements.txt --system

COPY src/ .

# Create directory structure for Alembic
RUN mkdir -p /app/models/db_schemes/mini_hr/

COPY docker/minihr/alembic.ini /app/models/db_schemes/mini_hr/alembic.ini

COPY docker/minihr/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

ENTRYPOINT ["/entrypoint.sh"]

# Command to run the application
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4"]
