FROM python:3.11-slim

ENV TZ=Asia/Seoul \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8766

WORKDIR /app

COPY common.py curriculum.py build_dashboard.py review_server.py ./
COPY templates ./templates

RUN mkdir -p /app/data /app/output /app/logs

EXPOSE 8766

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8766/api/health', timeout=3)" || exit 1

CMD ["python", "review_server.py", "--host", "0.0.0.0", "--port", "8766", "--no-open"]
