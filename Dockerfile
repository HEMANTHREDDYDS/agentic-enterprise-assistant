# One image for the API and the Streamlit UI (different commands).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MLFLOW_DISABLE_TELEMETRY=true \
    DO_NOT_TRACK=1 \
    HF_HOME=/opt/hf \
    MPLCONFIGDIR=/tmp/matplotlib

WORKDIR /app

# CPU-only PyTorch keeps the image far smaller than the default CUDA build.
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu

COPY requirements.txt .
RUN pip install -r requirements.txt

# Bake the embedding model into the image, then forbid Hub access at runtime.
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"
ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1

COPY . .

# Run as an unprivileged user; reports are the only writable path.
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /app/reports/charts /app/logs \
    && chown -R app:app /app/reports /app/logs
USER app

EXPOSE 8000 8501

CMD ["python", "-m", "backend.main"]
