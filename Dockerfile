FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# C++ runtime used by binary numerical/ONNX packages; no compiler is needed.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libstdc++6 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./requirements.txt
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements.txt \
    && python -m pip check

RUN useradd --create-home --uid 10001 appuser

COPY --chown=appuser:appuser app.py feature_store.py seed_features.py ./
COPY --chown=appuser:appuser examples/feature-rows.json ./examples/feature-rows.json
COPY --chown=appuser:appuser models/credit_scoring.onnx ./models/credit_scoring.onnx

ARG MODEL_VERSION=1
ENV MODEL_VERSION=${MODEL_VERSION}

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/v2/health/ready', timeout=2).close()"]

CMD ["python", "-m", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
