FROM python:3.13-alpine
RUN pip install --no-cache-dir PyYAML==6.0.3
WORKDIR /app
COPY app.py /app/app.py
ENV PORT=80 \
    CHECK_INTERVAL_MINUTES=60 \
    DATA_DIR=/data \
    PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 80
HEALTHCHECK --interval=60s --timeout=5s --start-period=120s \
  CMD wget -q -O /dev/null http://127.0.0.1:${PORT}/status.json || exit 1
CMD ["python", "-I", "/app/app.py"]
