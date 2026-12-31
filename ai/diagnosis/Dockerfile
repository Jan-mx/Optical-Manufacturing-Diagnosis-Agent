FROM python:3.11-slim@sha256:1042b61448fef4ba92d16a8c7eb4996d027568ce64792a7877fd88511e0af7c6

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy

COPY --from=ghcr.io/astral-sh/uv:0.12.7@sha256:95f2aa1fe59274951cfe9b0cbc7972e879ff1004bc8945d130a32eb0dbd85945 /uv /usr/local/bin/uv

WORKDIR /app
COPY ai/diagnosis/pyproject.toml ai/diagnosis/README.md ai/diagnosis/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-editable
COPY ai/diagnosis/src ./src
RUN uv sync --frozen --no-dev --no-editable \
    && groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app \
    && install -d -o app -g app /state \
    && rm /usr/local/bin/uv

USER app
ENV PATH="/app/.venv/bin:${PATH}"
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD ["/app/.venv/bin/python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=2)"]
CMD ["/app/.venv/bin/python", "-m", "uvicorn", "diagnosis_service.main:app", "--host", "0.0.0.0", "--port", "8080"]
