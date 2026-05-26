FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libva2 \
    libva-drm2 \
    mesa-va-drivers \
    vainfo && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV DATABASE_URL=postgresql+asyncpg://zhaoyun:zhaoyun56@192.168.1.100:5433/yingku
ENV POSTER_CACHE_DIR=/app/data/posters
ENV HLS_CACHE_DIR=/app/data/hls_cache
ENV HW_ACCEL=none

RUN mkdir -p /app/data /app/data/posters /app/data/hls_cache

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
