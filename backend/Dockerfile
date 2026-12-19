FROM python:3.12-slim AS base

ARG INSTALL_DEV=true

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install ffmpeg so official .m4a recordings (Rec1, Rec2_Eng, Rec3_Eng_Hin) decode to 16 kHz PCM
RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg && \
    rm -rf /var/lib/apt/lists/*

# Install runtime + AWS streaming voice dependencies (and optional dev/test tools)
COPY backend/pyproject.toml /app/backend/pyproject.toml
RUN pip install --upgrade pip && \
    if [ "$INSTALL_DEV" = "true" ]; then \
        pip install "/app/backend[voice,dev]"; \
    else \
        pip install "/app/backend[voice]"; \
    fi

# Create non-root user (UID 1001 per NFR-09 / T-14)
RUN groupadd -g 1001 auv && useradd -u 1001 -g auv -m auv

COPY backend /app/backend
COPY data /app/data
COPY benchmarks /app/benchmarks
COPY NOTICE.md /app/NOTICE.md

RUN chown -R auv:auv /app
USER 1001

ENV PYTHONPATH=/app:/app/backend
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
