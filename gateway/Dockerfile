FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app
COPY requirements.txt ./
COPY auth/ auth/
RUN pip install --no-cache-dir -r requirements.txt ./auth
COPY shared/ shared/
COPY mcp-data/ mcp-data/
COPY mcp-actions/ mcp-actions/
COPY mcp-knowledge/ mcp-knowledge/
COPY research-agent/ research-agent/
USER 65534:65534
ENTRYPOINT ["python", "-m", "uvicorn", "--host", "0.0.0.0", "--no-access-log"]
