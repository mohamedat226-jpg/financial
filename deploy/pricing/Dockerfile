# Build from the repository root: docker build -f deploy/pricing/Dockerfile .
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PRICING_DATA_DIR=/data
WORKDIR /app
COPY pricing_app/requirements.txt pricing_app/requirements.txt
RUN pip install --no-cache-dir -r pricing_app/requirements.txt
COPY pricing_app pricing_app
RUN useradd --uid 10001 --no-create-home app && mkdir /data /backups && chown app /data /backups
USER app
VOLUME ["/data", "/backups"]
EXPOSE 8002
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8002/healthz', timeout=4)"]
# One worker only: login throttling and the write lock live in the process
CMD ["python", "-m", "uvicorn", "pricing_app.api:app", "--host", "0.0.0.0", "--port", "8002"]
