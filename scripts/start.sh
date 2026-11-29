#!/bin/sh
set -e

mkdir -p /app/data /app/data/backups

echo "Running Alembic migrations..."
alembic upgrade head

echo "Starting uvicorn..."
exec uvicorn backend.main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers
