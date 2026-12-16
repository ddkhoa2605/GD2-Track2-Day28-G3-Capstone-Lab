FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=gateway_auth pyproject.toml *.py /tmp/day28-auth/
RUN pip install --no-cache-dir /tmp/day28-auth
COPY approval.py auth.py check_cp1.py config.py graph.py main.py model_chat.py prompts.py telemetry.py tools.py ./
USER 65534:65534
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
