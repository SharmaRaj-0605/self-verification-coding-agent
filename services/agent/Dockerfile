FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    ripgrep \
    build-essential \
    && rm -rf /var/lib/apt/lists/*
COPY services/agent/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY shared /app/shared
COPY services/agent/app /app/app
COPY frontend /app/frontend
COPY examples /app/examples
ENV PYTHONPATH=/app/shared:/app FRONTEND_DIR=/app/frontend
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
