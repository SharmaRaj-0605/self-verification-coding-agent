FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git ripgrep && rm -rf /var/lib/apt/lists/*
COPY services/indexing/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
ENV HF_HOME=/opt/hf
RUN python -c "from model2vec import StaticModel; StaticModel.from_pretrained('minishlab/potion-base-8M')"
COPY shared /app/shared
COPY services/indexing/app /app/app
COPY frontend /app/frontend
COPY examples /app/examples
ENV PYTHONPATH=/app/shared:/app FRONTEND_DIR=/app/frontend
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
