FROM python:3.13-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/app/model-cache

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
# Install the CPU wheel before resolving the rest of the requirements.
RUN python -m pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.13.0 \
    && python -m pip install --no-cache-dir -r requirements.txt \
    && python -m pip check

COPY alembic.ini ./
COPY migrations/ migrations/
COPY app/ app/
COPY data/demo-history.json.gz data/demo-history.json.gz

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/repos /app/model-cache \
    && chown -R appuser:appuser /app/repos /app/model-cache
USER appuser

EXPOSE 8000
CMD ["sh", "-c", "python -m alembic upgrade head && exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000"]
