# AgentCore Runtime only runs ARM64/Graviton containers. Build this with
# `docker buildx build --platform linux/arm64` (see scripts/build_and_push.sh) -
# a plain `docker build` on an x86 laptop will silently give you an amd64
# image that gets rejected at deploy time. This is the single most common
# first-deploy failure people report.
FROM --platform=linux/arm64 python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py graph.py mcp_tools.py memory_store.py ./

EXPOSE 8080

# Runs uvicorn internally via BedrockAgentCoreApp.run(); the SDK binds 0.0.0.0:8080.
CMD ["python", "app.py"]
