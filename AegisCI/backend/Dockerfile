# syntax=docker/dockerfile:1.7

# ---------- builder: resolve wheels into an isolated virtualenv ----------
FROM python:3.12-slim AS builder
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1
WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY requirements.txt .
RUN grep -v -E '^(pytest|pytest-asyncio)' requirements.txt > requirements.runtime.txt \
    && pip install -r requirements.runtime.txt

# ---------- runtime: slim image, non-root user, persistent data volume ----------
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    DATA_DIR=/data
RUN useradd --uid 10001 --create-home aegis \
    && mkdir -p /data && chown aegis:aegis /data
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY --chown=aegis:aegis app/ ./app/
USER aegis
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
