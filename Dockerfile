# syntax=docker/dockerfile:1
# Imagem da plataforma: a mesma serve para o web e para o worker (muda só o comando).

# --- etapa 1: instala as dependências com o uv ---------------------------------------
FROM python:3.13-slim AS construcao
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app

# Dependências primeiro, para o cache do Docker não refazer tudo a cada mudança no código.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --extra web --no-install-project

COPY src ./src
RUN uv sync --locked --no-dev --extra web --no-editable

# --- etapa 2: imagem final, sem o uv e sem ferramentas de construção ----------------
FROM python:3.13-slim
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATABASE_URL=sqlite:////dados/radar.db

RUN groupadd --system radar && useradd --system --gid radar --home /app radar \
    && mkdir -p /dados && chown radar:radar /dados
COPY --from=construcao --chown=radar:radar /app/.venv /app/.venv
WORKDIR /app
USER radar
VOLUME ["/dados"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8000/saude', timeout=4)" || exit 1

# Web por padrão. O worker usa: radar-transparencia worker
CMD ["radar-transparencia", "servidor", "--host", "0.0.0.0", "--porta", "8000"]
