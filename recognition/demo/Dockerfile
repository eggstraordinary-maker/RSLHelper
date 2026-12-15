FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY app.py .
USER 10001
EXPOSE 8081
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8081", "--workers", "1", "--ws", "websockets", "--ws-max-size", "262144", "--ws-max-queue", "1", "--ws-per-message-deflate", "false", "--no-access-log"]
