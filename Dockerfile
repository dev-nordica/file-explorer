# Imagem de produção da NORDICA-LIB (ver docs/dev/production.md).
# Construída a partir dos ficheiros do git: o .env, o var/ e o config/blocked.json nunca entram na imagem.
FROM python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependências primeiro (camada em cache enquanto o uv.lock não mudar)
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app ./app
COPY static ./static

# uid 1000: o mesmo da montagem CIFS (uid=1000 nas opções do volume)
RUN useradd --uid 1000 --create-home nordica \
    && mkdir -p /app/var /app/config \
    && chown nordica:nordica /app/var
USER nordica

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"]

# Um só processo: o indexador e o gerador de miniaturas vivem nele. O Caddy é o único que lhe chega.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
