# Kohda: an assistant defined by an agent folder (agents/<business>/AGENT.md + skills/) (FastAPI + LangGraph). Build from this folder: docker build -t kohda .
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY agents ./agents
RUN uv sync --frozen --no-dev
EXPOSE 8000
CMD ["sh", "-c", "uv run --no-dev uvicorn kohda.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
