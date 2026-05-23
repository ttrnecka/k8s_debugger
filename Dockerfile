FROM python:3.14-slim

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN pip install uv && uv sync --frozen --no-dev

COPY server.py k8s_client.py ./

ENV MCP_TRANSPORT=http
EXPOSE 8080

CMD ["uv", "run", "server.py"]