FROM python:3.12-slim

ENV PIP_ROOT_USER_ACTION=ignore \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
RUN adduser --disabled-password --gecos "" appuser
RUN mkdir -p /app/genetics && chown appuser:appuser /app/genetics
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY apps/api/server/ ./server/
COPY apps/worker/worker/ ./worker/
COPY apps/agents/agents/ ./agents/
COPY packages/py/analysis/ ./analysis/
COPY packages/py/auth/ ./auth/
COPY packages/py/licensing/ ./licensing/
COPY packages/py/compat_v1/ ./compat_v1/
COPY packages/py/contracts/ ./contracts/
COPY contracts/parity.json ./contracts/parity.json
COPY packages/py/db/ ./db/
COPY packages/py/plugin_sdk/ ./plugin_sdk/
COPY packages/py/homeassistant_mqtt/ ./homeassistant_mqtt/
COPY packages/py/notify/ ./notify/
COPY packages/py/runtime/ ./runtime/
COPY packages/py/storage/ ./storage/
COPY packages/py/normalization/ ./normalization/
COPY packages/py/replay/ ./replay/
COPY packages/py/observability/ ./observability/
COPY plugins/ ./plugins/
COPY db/schema.sql ./db/schema.sql
COPY db/migrations/ ./db/migrations/
COPY scripts/ ./scripts/

# The MCP read server (healthsave mcp): its own venv, so its dependencies never
# move the server's pinned ones. Clients run /opt/healthsave-mcp/bin/healthsave-mcp.
LABEL io.modelcontextprotocol.server.name="app.healthsave/observatory"
COPY packages/mcp/ /tmp/healthsave-mcp/
# Dependencies come from a hash-locked file (build tooling included), then the
# package itself without resolving anything new.
RUN python -m venv /opt/healthsave-mcp \
    && /opt/healthsave-mcp/bin/pip install --no-cache-dir --require-hashes \
        -r /tmp/healthsave-mcp/requirements.lock \
    && /opt/healthsave-mcp/bin/pip install --no-cache-dir --no-deps --no-build-isolation \
        /tmp/healthsave-mcp \
    && rm -rf /tmp/healthsave-mcp

USER appuser
EXPOSE 8000
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000"]
