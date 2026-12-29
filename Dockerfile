FROM python:3.12-slim

LABEL io.modelcontextprotocol.server.name="io.github.Yixuan0430/antigravity-codex-plugin" \
      org.opencontainers.image.source="https://github.com/Yixuan0430/antigravity-codex-plugin" \
      org.opencontainers.image.description="Run local OpenAI Codex natively in Google Antigravity via stdio with zero dependencies." \
      org.opencontainers.image.licenses="MIT"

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
