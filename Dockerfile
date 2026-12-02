FROM python:3.11-slim

WORKDIR /app

# Install sqlite3 for backup script
RUN apt-get update && apt-get install -y --no-install-recommends sqlite3 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini .
COPY alembic/ alembic/
COPY backend/ backend/
COPY config/ config/
COPY scripts/ scripts/

RUN mkdir -p /app/data /app/data/backups && chmod +x /app/scripts/start.sh /app/scripts/backup_db.sh

EXPOSE 8000

ENTRYPOINT ["/app/scripts/start.sh"]
