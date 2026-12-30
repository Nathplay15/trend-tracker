FROM python:3.11-slim

ARG VERSION=dev
LABEL org.opencontainers.image.title="Trend Tracker" \
      org.opencontainers.image.description="Spot the music videos that outperform (TikTok, Reels, Shorts, Douyin, Xiaohongshu, Bilibili)" \
      org.opencontainers.image.version="${VERSION}"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Europe/Paris \
    DATA_DIR=/app/data \
    APP_VERSION=${VERSION}

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app

VOLUME ["/app/data"]
EXPOSE 8000

# Shown as "healthy" by Arcane, Portainer and CasaOS
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"

# Single process: the scheduler runs inside the app (several workers = duplicate recaps)
# FORWARDED_ALLOW_IPS: reverse proxy IP trusted for the client IP (brute-force protection).
# Only use "*" if the app can be reached ONLY through the proxy.
ENV FORWARDED_ALLOW_IPS=127.0.0.1
CMD exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips "$FORWARDED_ALLOW_IPS"
