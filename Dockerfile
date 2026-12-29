FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY bridge ./bridge
COPY ui ./ui
COPY run_server.py ./run_server.py

RUN useradd --create-home --shell /usr/sbin/nologin mcp && \
    chown -R mcp:mcp /app

USER mcp

ENTRYPOINT ["python", "run_server.py"]
