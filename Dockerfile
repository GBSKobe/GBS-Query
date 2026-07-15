FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Snapshotted workbooks live in /app/data (created by prepare_deploy.py)
ENV GBS_DATA_DIR=/app/data

EXPOSE 8765
CMD uvicorn main:app --host 0.0.0.0 --port ${PORT:-8765}
