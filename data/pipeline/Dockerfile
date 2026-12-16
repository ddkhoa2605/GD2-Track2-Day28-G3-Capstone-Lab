# Build context là thư mục data/
FROM python:3.12.8-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY pipeline/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY sql sql
COPY contracts contracts
COPY generator generator
COPY pipeline pipeline
USER 65534
EXPOSE 8000
# Một worker: khóa ghi lake nằm trong tiến trình
CMD ["uvicorn", "pipeline.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
