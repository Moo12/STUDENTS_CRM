#!/usr/bin/env bash
set -e

cd "$(dirname "$0")"

# Create venv if it doesn't exist
if [ ! -d ".venv" ]; then
  echo "Creating virtual environment..."
  python3 -m venv .venv
fi

source .venv/bin/activate

# Install / sync dependencies
pip install -q -r requirements.txt

# Create .env from example if missing
if [ ! -f ".env" ]; then
  cp .env.example .env
  # Set minimal defaults so the app starts
  sed -i '' 's/^APP_PASSWORD=$/APP_PASSWORD=admin/' .env
  sed -i '' 's/^APP_SECRET_KEY=$/APP_SECRET_KEY=localsecret/' .env
  echo ".env created with default dev credentials (password: admin)"
fi

# Create data dir for SQLite
mkdir -p data

# Run migrations
alembic upgrade head

# Start dev server
echo ""
echo "Starting CRM at http://localhost:8000"
echo ""
uvicorn backend.main:app --reload --port 8000
